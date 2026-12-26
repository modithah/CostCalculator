package edu.upc.essi.catalog.optimizer;

import java.lang.invoke.MethodHandles;

import org.hypergraphdb.util.Pair;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import edu.upc.essi.catalog.constants.Const;
import edu.upc.essi.catalog.ops.GraphRegistry;
import edu.upc.essi.catalog.optimizer.costfunctions.SingletonMultiObjectiveDesignGoal;

/**
 * Shotgun hill climbing (paper Algorithm 1): restart from random designs until
 * {@link Const#PATIENCE} restarts in a row bring no improvement.
 *
 * Configure with system properties, e.g.
 * {@code -Ddocdesign.schema=... -Ddocdesign.workload=... -Ddocdesign.weights=0.7,0.2,0.05,0.05
 * -Ddocdesign.patience=15} (see {@link Const}).
 */
public class ShotgunHillClimbing {
	private static final Logger logger = LoggerFactory.getLogger(MethodHandles.lookup().lookupClass().getSimpleName());

	/** Consecutive failed restarts after which the search gives up. */
	static final int MAX_FAILURES = 5;

	public static void main(String[] args) {
		Pair<String, Double> best = search(Const.PATIENCE);
		if (best == null) {
			System.err.println("No design found: every restart failed (is the solver service running?)");
			System.exit(1);
		}
		System.out.println("You are done, the solution has a cost " + best.getSecond() + " with design \n"
				+ best.getFirst());
		GraphRegistry.delete(WorkflowExecutions.location(best));
	}

	/**
	 * Run the search and return the best design (its database is kept; see
	 * {@link WorkflowExecutions#run}), or {@code null} if every restart failed.
	 */
	public static Pair<String, Double> search(int patience) {
		return search(patience, () -> new WorkflowExecutions().run());
	}

	/** {@link #search(int)} with a custom restart (e.g. other weights or schema). */
	public static Pair<String, Double> search(int patience,
			java.util.function.Supplier<Pair<String, Double>> restart) {
		Pair<String, Double> best = null;
		int timesConverged = 0;
		int failures = 0;
		do {
			Pair<String, Double> solution = restart.get();
			SingletonMultiObjectiveDesignGoal.INSTANCE.destroy();
			// (a failed restart used to leave bestSoFar null forever, looping without end)
			if (solution == null) {
				if (++failures >= MAX_FAILURES) {
					logger.error(failures + " restarts in a row failed, giving up");
					break;
				}
				continue;
			}
			failures = 0;
			if (best == null) {
				best = solution;
			} else if (solution.getSecond() < best.getSecond()) {
				GraphRegistry.delete(WorkflowExecutions.location(best));
				best = solution;
				timesConverged = 0;
			} else {
				GraphRegistry.delete(WorkflowExecutions.location(solution));
				++timesConverged;
			}
			logger.info("restarts without improvement: " + timesConverged);
		} while (timesConverged < patience);
		return best;
	}
}
