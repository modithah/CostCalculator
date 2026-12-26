package edu.upc.essi.catalog.optimizer;

import java.lang.invoke.MethodHandles;
import java.util.Set;

import org.hypergraphdb.HyperGraph;
import org.hypergraphdb.util.Pair;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import com.google.common.collect.Sets;

import aima.core.search.framework.SearchAgent;
import aima.core.search.framework.problem.Problem;
import aima.core.search.local.HillClimbingSearch;
import edu.upc.essi.catalog.constants.Const;
import edu.upc.essi.catalog.cost.QueryBounds;
import edu.upc.essi.catalog.generators.GenerateRandomDesign;
import edu.upc.essi.catalog.ops.GraphRegistry;
import edu.upc.essi.catalog.ops.Graphoperations;
import edu.upc.essi.catalog.optimizer.costfunctions.NormalizedWeightedSum_DG;
import edu.upc.essi.catalog.optimizer.costfunctions.SingletonMultiObjectiveDesignGoal;
import edu.upc.essi.server.WebServer;

/** One restart of shotgun hill climbing: a random design improved until a local optimum. */
public class WorkflowExecutions {
	private static final Logger logger = LoggerFactory.getLogger(MethodHandles.lookup().lookupClass().getSimpleName());

	/** Canonical forms of the designs seen in the current climb (see DocDesignActionsFunction). */
	public static Set<String> usedConfigurations;
	public static Set<String> optimalConfigurations;
	public static Set<String> worstConfigurations;
	public static double optimalh;
	public static double worsth;

	public static void main(String[] args) {
		new WorkflowExecutions().run();
	}

	/** A restart with the configured weights and schema (see {@link Const}). */
	public Pair<String, Double> run() {
		double[] w = Const.WEIGHTS;
		return run(w[0], w[1], w[2], w[3], Const.SCHEMA_LOCATION, Const.HG_LOCATION_BOOK);
	}

	/**
	 * Run one restart.
	 *
	 * @return the final design ({@link Graphoperations#stringDesign}: its first line is the
	 *         location of the design's database, which is kept and must be deleted by the
	 *         caller) and its loss; {@code null} if the restart failed.
	 */
	public Pair<String, Double> run(double query, double size, double depth, double heterogeneity,
			String schema, String location) {
		usedConfigurations = Sets.newHashSet();
		optimalConfigurations = Sets.newHashSet();
		worstConfigurations = Sets.newHashSet();
		optimalh = Double.POSITIVE_INFINITY;
		worsth = Double.NEGATIVE_INFINITY;
		String schemaPath = schema == null ? Const.SCHEMA_LOCATION : schema;
		String workloadPath = WebServer.getWorkload() == null ? Const.WL_LOCATION : WebServer.getWorkload();
		try {
			QueryBounds.setCurrent(QueryBounds.forRun(schemaPath, workloadPath));
			HyperGraph G = GenerateRandomDesign.get(location, schemaPath);
			usedConfigurations.add(Graphoperations.canonicalDesign(G));
			SingletonMultiObjectiveDesignGoal.INSTANCE
					.init(new NormalizedWeightedSum_DG(G, query, size, depth, heterogeneity));
			Problem problem = new Problem(G, new DocDesignActionsFunction(), new DocDesignResultsFunction(),
					new DocDesignGoalTest());
			HillClimbingSearch search = new HillClimbingSearch(new DocDesignHeuristic());
			new SearchAgent(problem, search);
			HyperGraph out = (HyperGraph) search.getLastSearchState();
			Pair<String, Double> val = new Pair<>(Graphoperations.stringDesign(out),
					SingletonMultiObjectiveDesignGoal.INSTANCE.getDG().evaluate(out));
			GraphRegistry.releaseAllExcept(out);
			GraphRegistry.forget(out);
			out.close();
			return val;
		} catch (Exception e) {
			logger.error("restart failed", e);
			GraphRegistry.releaseAllExcept();
			return null;
		}
	}

	/** Location of the design database of a {@link #run} result. */
	public static String location(Pair<String, Double> result) {
		return result == null ? null : result.getFirst().split("\n")[0];
	}
}
