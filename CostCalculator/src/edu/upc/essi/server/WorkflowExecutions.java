package edu.upc.essi.server;

import java.io.File;
import java.util.UUID;

import org.hypergraphdb.util.Pair;

import edu.upc.essi.catalog.constants.Const;

/**
 * One restart for the web server: delegates to the optimizer's implementation.
 *
 * (This used to be a copy with its own static state, while the shared actions and results
 * functions read the optimizer's, which then was null: every server run failed.)
 */
public class WorkflowExecutions {
	public Pair<String, Double> run(double query, double size, double depth, double hetro, String jsonSchema) {
		return new edu.upc.essi.catalog.optimizer.WorkflowExecutions().run(query, size, depth, hetro, jsonSchema,
				Const.HG_LOCATION_BOOK + File.separator + UUID.randomUUID());
	}
}
