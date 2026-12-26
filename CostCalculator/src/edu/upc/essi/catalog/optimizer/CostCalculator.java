package edu.upc.essi.catalog.optimizer;

import edu.upc.essi.catalog.IO.FileReaderWriter;
import edu.upc.essi.catalog.IO.python.SolverCaller;
import edu.upc.essi.catalog.IO.python.SolverWriter;
import edu.upc.essi.catalog.constants.Const;
import edu.upc.essi.catalog.core.constructs.*;
import edu.upc.essi.catalog.cost.CostResult;
import edu.upc.essi.catalog.cost.QueryBounds;
import edu.upc.essi.catalog.metadata.GenerateMetadata;
import edu.upc.essi.catalog.ops.Graphoperations;
import edu.upc.essi.catalog.ops.Transformations;
import edu.upc.essi.catalog.query.calculation.QueryCalculator;
import edu.upc.essi.server.WebServer;
import org.apache.commons.lang3.mutable.MutableDouble;
import org.hypergraphdb.HGHandle;
import org.hypergraphdb.HyperGraph;
import org.hypergraphdb.util.Pair;
import org.json.JSONException;
import org.json.JSONObject;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.lang.invoke.MethodHandles;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;

public class CostCalculator {
    private static final Logger logger = LoggerFactory.getLogger(MethodHandles.lookup().lookupClass().getSimpleName());

    /** Documents larger than a block are out of the cache model's scope. */
    static final double MAX_DOC_SIZE = 4096 * 8;

    /**
     * Results per graph location. Every candidate design lives in its own (never modified
     * again) graph, and each design used to be evaluated -- writing and running the GEKKO
     * solver -- about four times: once by each cost function, by the results function and by
     * the hill climber.
     */
    private static final Map<String, CostResult> CACHE = Collections.synchronizedMap(
            new LinkedHashMap<String, CostResult>(256, 0.75f, true) {
                @Override
                protected boolean removeEldestEntry(Map.Entry<String, CostResult> eldest) {
                    return size() > 2000;
                }
            });

    public static void clearCache() {
        CACHE.clear();
    }

    public static CostResult calculateCost(HyperGraph graph) {
        String key = graph.getLocation();
        CostResult cached = CACHE.get(key);
        if (cached != null) {
            return cached;
        }
        CostResult result = compute(graph);
        CACHE.put(key, result);
        return result;
    }

    private static String workloadLocation() {
        String wlLocation = WebServer.getWorkload();
        return wlLocation == null ? Const.WL_LOCATION : wlLocation;
    }

    private static CostResult compute(HyperGraph graph) {
        GenerateMetadata metadataGen = new GenerateMetadata();
        metadataGen.setSizeandMultipliers(graph);

        ArrayList<Pair<Double, ArrayList<Atom>>> workload = FileReaderWriter.getWorkload(graph, workloadLocation());

        QueryFrequencies freq = QueryCalculator.CalculateFrequency(workload, graph);
        ArrayList<Pair<ArrayList<Atom>, HashMap<Hyperedge, Map<Atom, Double>>>> queryFrequencies = freq
                .getQueryFrequencies();
        HashMap<Hyperedge, Map<Atom, Double>> global = freq.getGlobalFrequencies();

        List<Hyperedge> firstLevels = Graphoperations.getAllFirstLevels(graph);
        HashMap<String, String> elmToString = new HashMap<>();
        MutableDouble collectionSize = new MutableDouble(0.0);
        ArrayList<ArrayList<DataIndexMetadata>> schema = generateSolverData(graph, global, firstLevels, elmToString,
                collectionSize);
        boolean outOfScope = false;
        for (ArrayList<DataIndexMetadata> arr : schema) {
            DataIndexMetadata data = arr.stream().filter(m -> m.isData()).findFirst().get();
            if (data.getSizeOrMult() > MAX_DOC_SIZE) {
                outOfScope = true;
            }
        }

        CostResult result = new CostResult();
        result.setWorkload(workload);
        result.setStorageSize(collectionSize.getValue());
        double worst = Transformations.getCostMinMax(graph, workload).getSecond();
        if (!outOfScope) {
            SolverWriter solver = new SolverWriter();
            solver.generateCode(schema);
            JSONObject missRates = SolverCaller.getMissRates();
            if (missRates == null)
                result.AddtoQueryCost(worst);
            else
                calculateQueryCosts(queryFrequencies, freq.getUnanswered(), firstLevels, elmToString, missRates,
                        result);
        } else {
            result.AddtoQueryCost(worst);
        }
        return result;
    }

    private static void calculateQueryCosts(
            ArrayList<Pair<ArrayList<Atom>, HashMap<Hyperedge, Map<Atom, Double>>>> queryFrequencies,
            List<Integer> unanswered, List<Hyperedge> firstLevels, HashMap<String, String> elmToString,
            JSONObject missRates, CostResult result) {
        QueryBounds bounds = QueryBounds.current();
        int queryIndex = -1;
        for (Pair<ArrayList<Atom>, HashMap<Hyperedge, Map<Atom, Double>>> pairs : queryFrequencies) {
            queryIndex++;
            if (unanswered.contains(queryIndex) && bounds != null) {
                // a query the design cannot answer costs its worst case (it used to cost nothing)
                result.AddtoQueryCost(bounds.getQuery(queryIndex));
                continue;
            }
            try {
                HashMap<Hyperedge, Map<Atom, Double>> costmap = pairs.getSecond();
                double cost = 0.0;
                for (Hyperedge hyp : firstLevels) {
                    Map<Atom, Double> collectionMap = costmap.get(hyp);
                    String collection = elmToString.get(hyp.getName());
                    if (collectionMap == null || collection == null) {
                        continue; // collection not accessed by the workload
                    }
                    cost += collectionMap.get(new Atom("~dummy")) * missRates.getDouble(collection);
                    for (Atom at : collectionMap.keySet()) {
                        String index = elmToString.get(hyp.getName() + "~" + at.getName());
                        if (!at.getName().equals("~dummy") && index != null) {
                            cost += collectionMap.get(at) * missRates.getDouble(index);
                        }
                    }
                }
                result.AddtoQueryCost(cost);
            } catch (JSONException e) {
                logger.error("missing miss rate", e);
                result.AddtoQueryCost(bounds != null ? bounds.getQuery(queryIndex) : 9999);
            }
        }
    }

    /**
     * One data entry and one index per accessed atom for every accessed collection.
     *
     * Heterogeneous collections (several top-level documents) used to map primary indexes they
     * never sent to the solver and to emit every secondary index once per document type, so
     * their miss rates were missing or misaligned. The document count is now the number of
     * root instances (it used to be the root's multiplier, which also counts nested copies).
     */
    private static ArrayList<ArrayList<DataIndexMetadata>> generateSolverData(HyperGraph graph,
            HashMap<Hyperedge, Map<Atom, Double>> global, List<Hyperedge> firstLevels,
            HashMap<String, String> elmToString, MutableDouble collectionSize) {
        ArrayList<ArrayList<DataIndexMetadata>> schema = new ArrayList<>();
        ArrayList<Hyperedge> notUsed = new ArrayList<>();
        int collectionCounter = 0;

        for (Hyperedge hyperedge : firstLevels) {
            collectionSize.add(hyperedge.getSize());
            Map<Atom, Double> freqs = global.get(hyperedge);
            if (freqs == null || freqs.get(new Atom("~dummy")) == 0) {
                notUsed.add(hyperedge);
                continue;
            }
            collectionCounter++;
            String collectionPrefix = "collection_" + collectionCounter;
            elmToString.put(hyperedge.getName(), collectionPrefix);
            ArrayList<DataIndexMetadata> col = new ArrayList<>();

            LinkedHashSet<Atom> roots = new LinkedHashSet<>();
            double docCount = 0.0;
            for (HGHandle secondLevel : hyperedge.findAll()) {
                Hyperedge doc = (Hyperedge) graph.get(secondLevel);
                Atom root = graph.get(doc.getRoot());
                if (roots.add(root)) {
                    docCount += root.getCount();
                }
            }

            int indexCount = 1;
            for (Atom root : roots) { // primary (_id-like) index per document type
                Double f = freqs.get(root);
                if (f != null && f != 0) {
                    col.add(new DataIndexMetadata(false, 1, docCount, f, DataIndexMetadata.DataType.UUID));
                    elmToString.put(hyperedge.getName() + "~" + root.getName(), collectionPrefix + "_index_" + indexCount);
                    indexCount++;
                }
            }
            for (Atom atom : freqs.keySet()) { // secondary index per other accessed atom
                if (atom.getName().equals("~dummy") || roots.contains(atom) || freqs.get(atom) == 0) {
                    continue;
                }
                double mult = hyperedge.getMultipliers().get(atom);
                col.add(new DataIndexMetadata(false, mult / docCount, mult, freqs.get(atom),
                        DataIndexMetadata.DataType.INT));
                elmToString.put(hyperedge.getName() + "~" + atom.getName(), collectionPrefix + "_index_" + indexCount);
                indexCount++;
            }

            col.add(new DataIndexMetadata(true, hyperedge.getSize() / docCount, docCount,
                    freqs.get(new Atom("~dummy")), DataIndexMetadata.DataType.DATA));
            schema.add(col);
        }
        firstLevels.removeAll(notUsed);
        return schema;
    }

}
