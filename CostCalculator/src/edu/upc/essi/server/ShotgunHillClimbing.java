package edu.upc.essi.server;

import java.lang.invoke.MethodHandles;
import java.time.Duration;
import java.time.Instant;

import org.hypergraphdb.util.Pair;
import org.json.JSONException;
import org.json.JSONObject;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** Shotgun hill climbing for the web server (shares the optimizer's loop). */
public class ShotgunHillClimbing {
	private static final Logger logger = LoggerFactory.getLogger(MethodHandles.lookup().lookupClass().getSimpleName());

	/**
	 * @return {@code runtime}, {@code utility} (loss) and {@code location} of the best design's
	 *         database, which the caller must delete; {@code error} if every restart failed
	 */
	public static JSONObject run(double query, double size, double depth, double hetro, String jsonSchema,
			int iters) {
		Instant start = Instant.now();
		Pair<String, Double> best = edu.upc.essi.catalog.optimizer.ShotgunHillClimbing.search(iters,
				() -> new WorkflowExecutions().run(query, size, depth, hetro, jsonSchema));
		Instant end = Instant.now();
		logger.info("Runtime " + Duration.between(start, end).getSeconds());
		JSONObject obj = new JSONObject();
		try {
			obj.put("runtime", Duration.between(start, end).getSeconds());
			if (best == null) {
				obj.put("error", "every restart failed (is the solver service running?)");
			} else {
				obj.put("utility", best.getSecond());
				obj.put("location", edu.upc.essi.catalog.optimizer.WorkflowExecutions.location(best));
			}
		} catch (JSONException e) {
			logger.error("cannot build result", e);
		}
		return obj;
	}
}
