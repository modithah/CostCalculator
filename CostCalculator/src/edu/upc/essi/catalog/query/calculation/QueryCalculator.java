package edu.upc.essi.catalog.query.calculation;

import java.lang.invoke.MethodHandles;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.LinkedList;
import java.util.List;
import java.util.Map;
import java.util.Queue;
import java.util.Set;
import java.util.stream.Collectors;

import org.hypergraphdb.HGHandle;
import org.hypergraphdb.HGQuery.hg;
import org.hypergraphdb.HyperGraph;
import org.hypergraphdb.util.Pair;

import edu.upc.essi.catalog.core.constructs.Atom;
import edu.upc.essi.catalog.core.constructs.Hyperedge;
import edu.upc.essi.catalog.core.constructs.QueryFrequencies;
import edu.upc.essi.catalog.core.constructs.Relationship;
import edu.upc.essi.catalog.enums.AtomTypeEnum;
import edu.upc.essi.catalog.ops.Graphoperations;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

public class QueryCalculator {

	public QueryCalculator() {
		// TODO Auto-generated constructor stub
	}
	private static final Logger logger = LoggerFactory.getLogger(MethodHandles.lookup().lookupClass().getSimpleName());
	public static QueryFrequencies CalculateFrequency(ArrayList<Pair<Double, ArrayList<Atom>>> workload,
			HyperGraph graph) {
		List<Hyperedge> firstLevels = Graphoperations.getAllFirstLevels(graph);
		HashMap<Hyperedge, Map<Atom, Double>> globalfrequencies = new HashMap<Hyperedge, Map<Atom, Double>>();
		QueryFrequencies result = new QueryFrequencies();
		Atom dummy = new Atom("~dummy");
		initializeFreqMap(firstLevels, globalfrequencies, dummy);

		int queryIndex = -1;
		for (Pair<Double, ArrayList<Atom>> pair : workload) {
			queryIndex++;

			HashMap<Hyperedge, Map<Atom, Double>> frequencies = new HashMap<Hyperedge, Map<Atom, Double>>();
			initializeFreqMap(firstLevels, frequencies, dummy);
			Queue<Hyperedge> winners = new LinkedList<>();
			double freq = pair.getFirst();
			ArrayList<Atom> remaining = new ArrayList<>(pair.getSecond());
			List<Hyperedge> candidatesWithRoot = firstLevels.stream()
					.filter(h -> h.getMultipliers().containsKey(remaining.get(0))).collect(Collectors.toList());
			SizeComparator sc = new SizeComparator();
			Collections.sort(candidatesWithRoot, sc);
			if (candidatesWithRoot.size() >= 1) { // get the smallest or the only collection can change to biggest
													// intersection
				winners.add(candidatesWithRoot.get(0));
			} else {
				// No collection stores the selection atom, so the query cannot be answered. (This
				// used to pick the collection with the largest overlap and then crash on the
				// missing selection atom.) Keep an empty entry so that query costs stay aligned
				// with the workload; CostCalculator charges it the worst case.
				result.addQueryFrequency(pair.getSecond(), frequencies);
				result.addUnanswered(queryIndex);
				continue;
			}

			if (!winners.isEmpty()) {
				Hyperedge first = winners.peek();
				Map<Atom, Double> entry = frequencies.get(first);

				double colValue = entry.get(dummy);
				double keyValue = entry.get(remaining.get(0));
				keyValue = keyValue + freq;
				// documents read = instances of the selected atom / its distinct values, i.e. how
				// many documents hold one given value. (This used to divide by the number of
				// documents, so every reference inside a document counted as a document read,
				// e.g. 125000 reads to find one user in a region document listing its users.)
				colValue = colValue + freq * first.getMultipliers().get(remaining.get(0))
						/ distinctValues(graph, remaining.get(0));
				entry.put(dummy, colValue);
				entry.put(remaining.get(0), keyValue);
				frequencies.put(first, entry);

				while (!winners.isEmpty() && !remaining.isEmpty()) {
//					logger.info(remaining);
					Hyperedge main = winners.poll();
//					logger.info(main);
					// covered atoms in query order (deterministic, unlike a HashSet)
					Set<Atom> covered = new java.util.LinkedHashSet<>();
					for (Atom a : remaining) {
						if (main.getMultipliers().containsKey(a)) {
							covered.add(a);
						}
					}
					remaining.removeAll(covered);

					Iterator<Atom> it = covered.iterator();
					ArrayList<Atom> alraedyDone = new ArrayList<>();
					while (it.hasNext()) {

						Atom atm = it.next(); // parent node that is connected
//						if (atm.getType() == AtomTypeEnum.Attribute) {  // if its a join Class is in the parent already and  attribute is in the 
						for (Atom rem : remaining) { // joined collection having also the class
							if (!alraedyDone.contains(rem)) {
								List<Hyperedge> candidates = firstLevels.stream().filter(
										h -> h.getMultipliers().containsKey(rem) && h.getMultipliers().containsKey(atm))
										.collect(Collectors.toList());
								Collections.sort(candidates, sc);
								if (candidates.size() > 0) {
									first = candidates.get(0); // to hyperedge
									entry = frequencies.get(first);
									Map<Atom, Double> rootEntry = frequencies.get(main);
									colValue = entry.get(dummy);
									keyValue = entry.get(atm); // you change the connected one atm exists in both parent
																// and
																// child to join
									keyValue = keyValue + rootEntry.get(dummy); // key is accessed the same frequency as
																				// the
																				// parent collection
									double distinct = distinctValues(graph, atm); // need
																															// to
																															// change
																															// for
																															// multiple
																															// entries

									// ((Atom) graph.get(first.getRoot())).getCount();
									colValue = colValue
											+ rootEntry.get(dummy) * first.getMultipliers().get(atm) / distinct;
									entry.put(dummy, colValue);
									entry.put(atm, keyValue);
									frequencies.put(first, entry);
									winners.add(first);
									alraedyDone.addAll(first.getMultipliers().keySet());
//									logger.info("done" + alraedyDone);
								}
							}
						}
//						}

					}

				}

				if (!remaining.isEmpty()) {
					result.addUnanswered(queryIndex); // some projections cannot be reached
				}
				result.addQueryFrequency(pair.getSecond(), frequencies);
				for (Hyperedge hyperedge : frequencies.keySet()) {
					Map<Atom, Double> localCol = frequencies.get(hyperedge);
					Map<Atom, Double> globalCol = globalfrequencies.get(hyperedge);
					for (Atom atom : localCol.keySet()) {
						Double localVal = localCol.get(atom);
						Double globalval = globalCol.get(atom);
						globalval = globalval + localVal;
						globalCol.put(atom, globalval);
					}
					globalfrequencies.put(hyperedge, globalCol);
				}

			}

		}

		double totalSum = 0;

//		globalfrequencies.values().forEach(val -> {
//			val.values().forEach(d -> {
//				increase(totalSum, d);
//			});
//		});
//		;
		
		for (Map<Atom, Double> map : globalfrequencies.values()) {
			for (Atom key : map.keySet()) {
				totalSum=totalSum+map.get(key);
			}
		}
		

//		logger.info("#################### ------>"+totalSum);
		
		for (Map<Atom, Double> map : globalfrequencies.values()) {
			for (Atom key : map.keySet()) {
				if (map.get(key) > 0) {
					map.put(key, map.get(key) / totalSum);
				}
			}
		}

		result.setGlobalFrequencies(globalfrequencies);
		return result;

	}


	/**
	 * Number of distinct values of an atom: the instance count of its entity (attributes take
	 * the count of the entity that owns them).
	 */
	static double distinctValues(HyperGraph graph, Atom atom) {
		HGHandle handle = Graphoperations.getAtomByName(graph, atom.getName());
		Atom stored = handle == null ? atom : graph.get(handle);
		if (stored.getType() == AtomTypeEnum.Class) {
			return Math.max(stored.getCount(), 1);
		}
		if (handle != null) {
			for (HGHandle rh : graph.findAll(hg.and(hg.type(Relationship.class), hg.incident(handle)))) {
				Relationship r = graph.get(rh);
				if (r.getTargetAt(1).equals(handle)) {
					Atom owner = graph.get(r.getTargetAt(0));
					if (owner.getType() == AtomTypeEnum.Class) {
						return Math.max(owner.getCount(), 1);
					}
				}
			}
		}
		return 1.0;
	}

	private static void initializeFreqMap(List<Hyperedge> firstLevels,
										  HashMap<Hyperedge, Map<Atom, Double>> frequencies, Atom dummy) {
		for (Hyperedge hyperedge : firstLevels) {
			HashMap<Atom, Double> map = new HashMap<Atom, Double>();

			map.put(dummy, 0.0);
			for (Atom atom : hyperedge.getMultipliers().keySet()) {
				map.put(atom, 0.0);
			}
			frequencies.put(hyperedge, map);
		}
	}

}
