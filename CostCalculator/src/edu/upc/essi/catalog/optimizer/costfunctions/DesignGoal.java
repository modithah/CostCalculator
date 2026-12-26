package edu.upc.essi.catalog.optimizer.costfunctions;

import org.hypergraphdb.HyperGraph;

public class DesignGoal {

    public double evaluate(HyperGraph G) {
        // (this was Double.valueOf(null), which throws a NullPointerException)
        throw new UnsupportedOperationException(getClass().getSimpleName() + " does not implement evaluate");
    }

}
