package edu.upc.essi.catalog.optimizer;

import java.lang.invoke.MethodHandles;
import java.util.Set;
import java.util.function.Predicate;

import org.hypergraphdb.HyperGraph;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import com.google.common.collect.Sets;

import aima.core.agent.Action;
import aima.core.search.framework.problem.ActionsFunction;
import edu.upc.essi.catalog.ops.GraphRegistry;
import edu.upc.essi.catalog.ops.Graphoperations;
import edu.upc.essi.catalog.ops.Transformations;
import edu.upc.essi.catalog.optimizer.actions.ActionsCatalog;
import edu.upc.essi.catalog.optimizer.actions.AppliedAction;

/**
 * Neighbours of a design: every applicable group, embed and segregate transformation, each
 * applied to its own copy and kept only if it succeeded and produced a design not seen before
 * in this hill climb.
 *
 * Fixes: the duplicate check hashed {@link Graphoperations#stringDesign}, which includes the
 * database location, so it never matched; failed transformations were still offered as moves;
 * and each candidate was transformed twice on two copies.
 */
public class DocDesignActionsFunction implements ActionsFunction {
    private static final Logger logger = LoggerFactory.getLogger(MethodHandles.lookup().lookupClass().getSimpleName());

    @Override
    public Set<Action> actions(Object o) {
        HyperGraph G = (HyperGraph) o;
        // hill climbing never goes back: designs other than the current one are no longer needed
        GraphRegistry.releaseAllExcept(G);
        Set<Action> actions = Sets.newLinkedHashSet();

        Transformations.getGroupCandidates(G).forEach(c ->
                consider(G, ActionsCatalog.GROUP, g -> Transformations.group(g, c), actions));
        Transformations.getEmbedCandidates(G).forEach(c ->
                consider(G, ActionsCatalog.EMBED, g -> Transformations.embed(g, c), actions));
        Transformations.getUnionCandidates(G).forEach(c ->
                consider(G, ActionsCatalog.UNION, g -> Transformations.union(g, c.getFirst(), c.getSecond()), actions));
        Transformations.getFlattenCandidates(G).forEach(c ->
                consider(G, ActionsCatalog.FLATTEN, g -> Transformations.flatten(g, c), actions));
        Transformations.getSegregateCandidates(G).forEach(c ->
                consider(G, ActionsCatalog.SEGREGATE,
                        g -> Transformations.segregate(g, c.getFirst(), c.getSecond()), actions));

        logger.info("ACTIONS  " + actions.size());
        return actions;
    }

    private static void consider(HyperGraph G, ActionsCatalog type, Predicate<HyperGraph> transformation,
                                 Set<Action> actions) {
        HyperGraph candidate = Graphoperations.makeGraphCopy(G);
        boolean applied;
        try {
            applied = transformation.test(candidate);
        } catch (RuntimeException e) {
            logger.warn(type + " failed", e);
            applied = false;
        }
        if (applied && WorkflowExecutions.usedConfigurations.add(Graphoperations.canonicalDesign(candidate))) {
            actions.add(new AppliedAction(type, candidate));
        } else {
            GraphRegistry.release(candidate);
        }
    }
}
