package edu.upc.essi.catalog.optimizer.actions;

import aima.core.agent.impl.DynamicAction;
import org.hypergraphdb.HyperGraph;

/**
 * A transformation that has already been applied to its own copy of the design.
 *
 * The actions function used to transform one copy to check for duplicates, throw it away, and
 * keep a second untransformed copy that the results function transformed again.
 */
public class AppliedAction extends DynamicAction {
    private final HyperGraph G;

    public AppliedAction(ActionsCatalog type, HyperGraph G) {
        super(type.name());
        this.G = G;
    }

    public HyperGraph getG() {
        return G;
    }

    // identity semantics: every applied action owns a distinct graph
    @Override
    public boolean equals(Object o) {
        return this == o;
    }

    @Override
    public int hashCode() {
        return System.identityHashCode(this);
    }
}
