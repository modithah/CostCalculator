package edu.upc.essi.catalog.ops;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.Iterator;
import java.util.LinkedList;
import java.util.List;

import org.hypergraphdb.HGHandle;
import org.hypergraphdb.HyperGraph;
import org.hypergraphdb.util.Pair;

import com.c05mic.generictree.Node;
import com.c05mic.generictree.Tree;

import org.hypergraphdb.HGQuery.hg;

import edu.upc.essi.catalog.constants.Const;
import edu.upc.essi.catalog.core.constructs.Atom;
import edu.upc.essi.catalog.core.constructs.Element;
import edu.upc.essi.catalog.core.constructs.Hyperedge;
import edu.upc.essi.catalog.core.constructs.RelStructure;
import edu.upc.essi.catalog.core.constructs.Relationship;
import edu.upc.essi.catalog.enums.AtomTypeEnum;
import edu.upc.essi.catalog.enums.HyperedgeTypeEnum;

public final class CostOperations {

    public static double CalculateCounts(HGHandle hyperedgehandle) {

//		2("Handle is sss" + hyperedgehandle);

        HyperGraph graph = Const.graph();
//		IncidenceSet incidence = graph.getIncidenceSet(hyperedgehandle);

//        HGSearchResult<Object> incidence = graph.find(hg.contains(hyperedgehandle));

        
        
        Hyperedge hyperedge = graph.get(hyperedgehandle);

        Iterator<HGHandle> incidence = hyperedge.getParents().iterator();
        
//		logger.info(hyperedge);
        double count = 0;
        Iterator<HGHandle> iter = hyperedge.findAll().iterator();// findall(hg.anyHandle());
        HGHandle parentAtomHandle, childAtomHandle = null;
        String childName = "";
        HashMap<Atom, HGHandle> candidateAtoms = new HashMap<>();
        ArrayList<HGHandle> relationships = new ArrayList<>();

        // go throuhg all the second level/ structs (ideally it should be one)
        while (iter.hasNext()) {
            HGHandle hgHandle = iter.next();
            Hyperedge secondlevel = graph.get(hgHandle); // got the struct/second level
//			logger.info("XXXXXXXXXX" + secondlevel);
            Iterator<HGHandle> seconditer = secondlevel.findAll().iterator();
            while (seconditer.hasNext()) {
                HGHandle hgHandle2 = (HGHandle) seconditer.next();

                Object a = graph.get(hgHandle2);

                if (a.getClass().equals(Atom.class) && ((Atom) a).getType() == AtomTypeEnum.Class) {

                    candidateAtoms.put((Atom) a, hgHandle2);
//					logger.info("child " + ((Atom) a).getName());
                }

                if (a.getClass().equals(Relationship.class)) {
                    relationships.add(hgHandle2);
                }
            }

            ArrayList<Atom> atoms = new ArrayList<>();
            candidateAtoms.keySet().iterator().forEachRemaining(atoms::add);

            if (atoms.size() == 1) {
//				logger.info("OOOOOOOONEEEEEEEEE");
                count = (atoms.get(0)).getCount(); // find the class atom
                childAtomHandle = candidateAtoms.get(atoms.get(0));
                childName = atoms.get(0).getName();
            } else {
//				logger.info("MMMMMMMMMMMMMMMMMOOOOOOOOOOOORRRRRREEEEEEEEEE");
                for (int i = 0; i < atoms.size(); i++) {
                    ArrayList<Boolean> evals = new ArrayList<>();
                    Atom atom1 = atoms.get(i);
                    for (int j = 0; j < atoms.size(); j++) {
                        if (i != j) {
                            Atom atom2 = atoms.get(j);
                            HGHandle rel = Graphoperations.getRelationshipByNameAtoms(graph, "has" + atom2.getName(),
                                    candidateAtoms.get(atom1), candidateAtoms.get(atom2));
//							logger.info("sssss" + rel);
                            if (rel != null && relationships.contains(rel)) {
                                evals.add(true);
                            } else
                                break;
                        }
                    }
                    if (evals.size() == atoms.size() - 1) {
                        if (!evals.contains(false)) {
                            count = (atom1).getCount(); // find the root atom
                            childAtomHandle = candidateAtoms.get(atom1);
                            childName = atom1.getName();
                        }
                    }
                }
            }
        }

//		logger.info("UUUUUUUUUUUUUUUUUUUUUUUUUUUUU" + hyperedge.getType());
        switch (hyperedge.getType()) {

            // In first level it contains a second level that has a class that has the count
            case FirstLevel:

//			logger.info("setting count  " + count);
//			hyperedge.setCount(count);

                break;

            // in set it has a struct that has a class atom with count
            case Set:
                // need to find the parent struct / second level

//			for (HGHandle hgHandle : incidence) {

                while (incidence.hasNext()) {
                    // print here to see the parents

                    Object hyper = graph.get((HGHandle) incidence.next());
                    if (hyper.getClass().equals(Hyperedge.class)
                            && (((Hyperedge) hyper).getType() == HyperedgeTypeEnum.SecondLevel || // found the second level
                            // or
                            // struct parent
                            ((Hyperedge) hyper).getType() == HyperedgeTypeEnum.Struct)) {
                        // check the class atom of the parent
                        Hyperedge secondlevel = (Hyperedge) hyper;
//					logger.info("LLLLLLLLLLLL" + hyper);
                        Iterator<HGHandle> iteratorOfParent = secondlevel.findAll().iterator();
                        while (iteratorOfParent.hasNext()) {
                            HGHandle hgHandle2 = (HGHandle) iteratorOfParent.next();
                            Object atomobject = graph.get(hgHandle2);
                            // this is to find the atom
                            if (atomobject.getClass().equals(Atom.class)
                                    && ((Atom) atomobject).getType() == AtomTypeEnum.Class) {
//							logger.info("---------------------------------" + ((Atom) atomobject).getName());
                                HGHandle rel = Graphoperations.getRelationshipByNameAtoms(graph, "has" + childName,
                                        hgHandle2, childAtomHandle);

                                Relationship relationship = graph.get(rel);

//							logger.info("SSSSSSSSSSSSSSSSSSSSSSSSSSS         " + relationship.getMultiplicity());
//									hg.getOne(graph,
//									hg.and(hg.type(Relationship.class), hg.orderedLink(hgHandle2, childAtomHandle))); // find
                                // the

                                count = relationship.getMultiplicity();
                                hyperedge.setCount(count);
                            }
                        }
                    }
                }

                break;
            default:
                break;
        }
        graph.update(hyperedge);
        return count;
    }

    public static double CalculateCounts(HGHandle hyperedgehandle, HGHandle childHandle) {

        double multiplier = 1.0;
        HyperGraph graph = Const.graph();
        Hyperedge hyperedge = graph.get(hyperedgehandle);
        if (hyperedge.getType() == HyperedgeTypeEnum.SecondLevel) {
            multiplier = ((Atom) graph.get(hyperedge.getRoot())).getCount();
        } else if (hyperedge.getType() == HyperedgeTypeEnum.Set) {
            HGHandle parent = hyperedge.getIncidenceSet().first(); // Set will always have one parent
            Hyperedge parentHyperedge = graph.get(parent);
            Hyperedge childhyperedge = graph.get(childHandle);
            Relationship relationship = (Relationship) parentHyperedge
                    .findOne(hg.and(hg.orderedLink(hg.anyHandle(), childhyperedge.getRoot())));
            multiplier = relationship.getMultiplicity();
        }

        return multiplier;
    }

    public static Pair<Double, HashMap<Atom, Double>> CalculateSize(HyperGraph graph, Element e) {
//        logger.info("--"+e.toString());
        double size = 0.0;
        HashMap<Atom, Double> map = new HashMap<>();
        if (e instanceof Atom) {
            size = ((Atom) e).getSize();
            map.put((Atom) e, 1.0);
        } else if (e instanceof Hyperedge) {
            switch (((Hyperedge) e).getType()) {
                case FirstLevel:
                    break;
                case SecondLevel:
                    break;
                case Set:
                    HGHandle parentHandle = e.getParents().get(0);
//                            Graphoperations.getParentHyperedges(graph, graph.getHandle(e)).get(0);
                    Hyperedge parent = ((Hyperedge) graph.get(parentHandle));
                    size = ((Hyperedge) e).getName().length()
                            * CalculateMultiplier(graph, parent, graph.get(parent.getRoot()));
                    break;
                case Struct:
//				logger.info(Graphoperations.getParentHyperedges(graph, graph.getHandle(e)));
                    List<HGHandle> parents = e.getParents();

                    if (((Hyperedge) graph.get(parents.get(0)))
                            .getType() == HyperedgeTypeEnum.Set) { // embedded inside a set (always have 1 parent)
                        // name is added by the parent set
                    } else { // embedded set
                        HGHandle pHandle = e.getParents().get(0);
//                                Graphoperations.getParentHyperedges(graph, graph.getHandle(e)).get(0);
                        Hyperedge p = ((Hyperedge) graph.get(pHandle));
                        // the key name is stored once per embedded instance; the caller multiplies
                        // this size by the number of instances (it used to be multiplied by the
                        // parent's document count here as well, i.e. counted count^2 times)
                        size = ((Hyperedge) e).getName().length();
                    }
                    break;
                default:
                    break;
            }
//			logger.info("OOOOOOOOO" + e);
            for (HGHandle childHandle : ((Hyperedge) e).findAll()) {
                Element child = graph.get(childHandle);
//				logger.info("Child is ---" + child);
                double multiplier = CalculateMultiplier(graph, (Hyperedge) e, child);
                Pair<Double, HashMap<Atom, Double>> result = CalculateSize(graph, child);
//				logger.info("size before" + size);
                size = size + result.getFirst() * multiplier;
//				logger.info(child + "          " + result.getFirst());
//				logger.info("size            " + size);
//				logger.info(e + "multiplXXXX         " + multiplier);
//				logger.info("existing = "+map);logger.info(e+"multipl         "+multiplier);
//				logger.info("existing = " + map);
//				logger.info("new = " + result.getSecond());


                // TODO: hetetogeneous collections
//				if (((Hyperedge) e).getType() == HyperedgeTypeEnum.FirstLevel) {
//					for (Atom key : result.getSecond().keySet()) {
//						logger.info("putting  " + key + " before " + map.get(key) + "getting "
//								+ result.getSecond().get(key));
//					}
//					logger.info("Size is " +size);
//				}

                for (Atom key : result.getSecond().keySet()) {
                    map.merge(key, result.getSecond().get(key) * multiplier, Double::sum);
                }

            }
        }
        Pair<Double, HashMap<Atom, Double>> p = new Pair<Double, HashMap<Atom, Double>>(size, map);
        return p;
    }

    private static double CalculateMultiplier(HyperGraph graph, Hyperedge e, Element child) {
        double multiplier = 1.0;

//		logger.info(e + "----->" + child);
        if (!(child instanceof Relationship)) {

            if (e.getType() == HyperedgeTypeEnum.SecondLevel && child instanceof Atom) {
                Atom root = (Atom) graph.get(e.getRoot());
                List<HGHandle> attributes = Graphoperations.getAttributesClass(graph, e.getRoot());
                if (attributes.contains(graph.getHandle(child)) || root == child) {
//                    logger.info("FFFFFFFFFFFFF");

                    multiplier = root.getCount();
                } else { // find the path to the root
//logger.info("OOOOOOOOOOOOOOOOOOOOOO" + e.getName());
                    ArrayList<RelStructure> relationships = makeRelStructures(graph, e);
//					logger.info(relationships);
                    Tree<RelStructure> tree = makeTree(graph, e, relationships);
//                    ArrayList<Node<RelStructure>> y = tree.getPreOrderTraversal();
//                    y.forEach(x->{
//                        logger.info(x.getData().from+"-->"+x.getData().to);
//                    });

                    multiplier = getMultiplierForLeaf(graph, child, tree) * root.getCount();
                }

            } else if (e.getType() == HyperedgeTypeEnum.Struct && child instanceof Atom) {
                // e.g. a reference list (C_ID) stored inside an embedded document
                Atom root = (Atom) graph.get(e.getRoot());
                List<HGHandle> attributes = Graphoperations.getAttributesClass(graph, e.getRoot());
                if (!(attributes.contains(graph.getHandle(child)) || root == child)) {
                    ArrayList<RelStructure> relationships = makeRelStructures(graph, e);
                    Tree<RelStructure> tree = makeTree(graph, e, relationships);
                    multiplier = getMultiplierForLeaf(graph, child, tree);
                }
            } else if (e.getType() == HyperedgeTypeEnum.Set) {
                Hyperedge parentStruct = ((Hyperedge) graph
                        .get(Graphoperations.getParentHyperedges(graph, graph.getHandle(e)).get(0)));
//				logger.info("making for" + parentStruct);
                ArrayList<RelStructure> parentRels = makeRelStructures(graph, parentStruct);

//				logger.info(parentRels);

                Tree<RelStructure> tree = makeTree(graph, parentStruct, parentRels);
                ArrayList<RelStructure> setRels = new ArrayList<>();
                e.getAll(hg.type(Relationship.class)).stream().forEach(o -> {
                    setRels.add(getEmptyRelStructForRelationship(graph, (Relationship) o));
                });

                addRelationshipToTree(setRels, tree);
                multiplier = getMultiplierForLeaf(graph, child, tree);
                if (parentStruct.getType() == HyperedgeTypeEnum.SecondLevel) {
                    multiplier = multiplier * ((Atom) graph.get(parentStruct.getRoot())).getCount();
                }

            } else if ((e.getType() == HyperedgeTypeEnum.Struct || e.getType() == HyperedgeTypeEnum.SecondLevel)
                    && child instanceof Hyperedge && ((Hyperedge) child).getType() == HyperedgeTypeEnum.Struct) {

                ArrayList<RelStructure> relationships = makeRelStructures(graph, e);
                Tree<RelStructure> tree = makeTree(graph, e, relationships);

                multiplier = getMultiplierForLeaf(graph, child, tree);

                if (e.getType() == HyperedgeTypeEnum.SecondLevel) {
                    multiplier = multiplier * ((Atom) graph.get(e.getRoot())).getCount();
                }

//				logger.info("MMMMMMMMMM" + multiplier);
            }

//			else if ((e.getType() == HyperedgeTypeEnum.Struct || e.getType() == HyperedgeTypeEnum.SecondLevel) && child instanceof Hyperedge
//					&& ((Hyperedge) child).getType() == HyperedgeTypeEnum.Set) {
//				logger.info("RRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRRR");
//				multiplier =
//			}
        }
        return multiplier;
    }

    /**
     * Product of the multiplicities on the path from the tree's root to the root/atom of
     * {@code leafChild} (1 if it is not in the tree).
     *
     * (It used to multiply the multiplicities of every path ending at the atom, and for an atom
     * in the middle of a path it multiplied from the atom down to the leaf instead of from the
     * root to the atom.)
     */
    private static double getMultiplierForLeaf(HyperGraph graph, Element leafChild, Tree<RelStructure> tree) {
        Atom leafAtom = leafChild instanceof Hyperedge ? graph.get(((Hyperedge) leafChild).getRoot())
                : (Atom) leafChild;
        double best = 1.0;
        int bestDepth = Integer.MAX_VALUE; // shortest path wins (atoms can appear twice in cycles)
        for (ArrayList<Node<RelStructure>> path : tree.getPathsFromRootToAnyLeaf()) {
            double multiplier = 1.0;
            for (int depth = 0; depth < path.size() && depth < bestDepth; depth++) {
                Node<RelStructure> node = path.get(depth);
                HashMap<Atom, Double> map = node.getData().mult;
                if (map != null) {
                    multiplier = multiplier * map.get(node.getData().to);
                }
                if (node.getData().to == leafAtom) {
                    best = multiplier;
                    bestDepth = depth;
                    break;
                }
            }
        }
        return best;
    }

    private static ArrayList<RelStructure> makeRelStructures(HyperGraph graph, Hyperedge hyperedge) {
//		=graph.g
        hyperedge = graph.get(graph.findOne(hg.eq(hyperedge)));
//		hyperedge.print(0);
        List<HGHandle> allRelationships = hyperedge.findAll(hg.type(Relationship.class));

        Iterator<HGHandle> seconditer = hyperedge.findAll(hg.type(Relationship.class)).iterator();
        ArrayList<RelStructure> relationships = new ArrayList<RelStructure>();
        while (seconditer.hasNext()) {
            HGHandle hgHandle2 = (HGHandle) seconditer.next();
            Relationship r = graph.get(hgHandle2);
//			logger.info("XXXXXXXXXXX" + r);
            Atom elm1 = graph.get(r.getTargetAt(0));
            Atom elm2 = graph.get(r.getTargetAt(1));

            if (elm1.getType() == AtomTypeEnum.Class && elm2.getType() == AtomTypeEnum.Class) {
//				logger.info(elm1+"----"+elm2);
                RelStructure st = getEmptyRelStructForRelationship(graph, r);
                relationships.add(st);
//				logger.info(relationships);
            }
        }


//		allRelationships.stream().forEach(x -> {
//			Relationship r=graph.get(x);
//			logger.info(r.getName());
//			Atom elm1 = graph.get(r.getTargetAt(0));
//			Atom elm2 = graph.get(r.getTargetAt(1));
//			if (elm1.getType() == AtomTypeEnum.Class && elm2.getType() == AtomTypeEnum.Class) {
//				RelStructure st = getEmptyRelStructForRelationship(graph, r);
//				relationships.add(st);
//			}
//		});
        return relationships;
    }

    private static RelStructure getEmptyRelStructForRelationship(HyperGraph graph, Relationship r) {
        Atom elm1 = graph.get(r.getTargetAt(0));
        Atom elm2 = graph.get(r.getTargetAt(1));

        // {"A": {"B": "x~y"}}: each B relates to x A's (multiplicities[0]) and each A to y B's
        // (multiplicities[1]). map.get(atom) is the number of `atom` instances reached from one
        // instance of the other end. (These used to be looked up by the alphabetical order of the
        // two atom names, which reversed every relationship declared from the "larger" name.)
        HashMap<Atom, Double> map = new HashMap<>();
        map.put(elm1, r.getMultiplicities()[0]);
        map.put(elm2, r.getMultiplicities()[1]);

        RelStructure st = new RelStructure(r, null);
        st.mult = map;
//		logger.info("----------------------------------------------");
//		logger.info(map);
        return st;
    }

    private static Tree<RelStructure> makeTree(HyperGraph graph, Hyperedge parent,
                                               ArrayList<RelStructure> relationships) {
//		logger.info("makeTree");
        Node<RelStructure> root = new Node<RelStructure>(
                new RelStructure(null, null, null, graph.get(parent.getRoot())));
        Tree<RelStructure> tree = new Tree<>(root);

        addRelationshipToTree(relationships, tree);
        return tree;
    }

    /**
     * Attach each relationship once, under the shallowest node it connects to (breadth first).
     * Relationships that never connect to the tree are ignored.
     *
     * (It used to attach a relationship under every matching node, duplicating paths in cyclic
     * structures, and looped forever on a relationship that never connected.)
     */
    private static void addRelationshipToTree(ArrayList<RelStructure> relationships, Tree<RelStructure> tree) {
        ArrayList<RelStructure> pending = new ArrayList<>(relationships);
        relationships.clear();
        boolean progress = true;
        while (!pending.isEmpty() && progress) {
            progress = false;
            for (Iterator<RelStructure> it = pending.iterator(); it.hasNext(); ) {
                RelStructure rel = it.next();
                Node<RelStructure> target = null;
                LinkedList<Node<RelStructure>> queue = new LinkedList<>();
                queue.add(tree.getRoot());
                while (!queue.isEmpty() && target == null) {
                    Node<RelStructure> node = queue.poll();
                    if (rel.mult.keySet().contains(node.getData().to) && !onPathTo(node, rel)) {
                        target = node;
                    }
                    queue.addAll(node.getChildren());
                }
                if (target != null) {
                    rel.from = target.getData().to;
                    for (Atom a : rel.mult.keySet()) {
                        if (a != target.getData().to) {
                            rel.to = a;
                        }
                    }
                    target.addChild(new Node<RelStructure>(rel));
                    it.remove();
                    progress = true;
                }
            }
        }
    }

    /** True if {@code rel} already leads into {@code node} or one of its ancestors. */
    private static boolean onPathTo(Node<RelStructure> node, RelStructure rel) {
        for (Node<RelStructure> n = node; n != null; n = n.getParent()) {
            if (n.getData().rel != null && n.getData().rel == rel.rel) {
                return true;
            }
        }
        return false;
    }

}
