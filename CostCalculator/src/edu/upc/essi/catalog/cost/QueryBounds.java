package edu.upc.essi.catalog.cost;

import java.io.File;
import java.lang.invoke.MethodHandles;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.apache.commons.io.FileUtils;
import org.hypergraphdb.HGHandle;
import org.hypergraphdb.HyperGraph;
import org.hypergraphdb.util.Pair;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import edu.upc.essi.catalog.IO.FileReaderWriter;
import edu.upc.essi.catalog.constants.Const;
import edu.upc.essi.catalog.core.constructs.Atom;
import edu.upc.essi.catalog.core.constructs.Hyperedge;
import edu.upc.essi.catalog.core.constructs.QueryFrequencies;
import edu.upc.essi.catalog.core.constructs.Relationship;
import edu.upc.essi.catalog.enums.HyperedgeTypeEnum;
import edu.upc.essi.catalog.loaders.LoadGraph;
import edu.upc.essi.catalog.metadata.GenerateMetadata;
import edu.upc.essi.catalog.ops.Graphoperations;
import edu.upc.essi.catalog.query.calculation.QueryCalculator;

/**
 * Upper bound of the query-cost objective: the cost of every query on the normalised design
 * (one collection per entity, every relationship stored as references on both sides) if every
 * document and index access missed the cache.
 *
 * The original bound summed every instance reachable from the selection in the ER graph,
 * which for RUBiS is about 10^5 times larger than any real design's cost, so the query weight of
 * the loss had practically no effect. The per-query values are also the cost charged to a query
 * a design cannot answer.
 */
public final class QueryBounds {
	private static final Logger logger = LoggerFactory.getLogger(MethodHandles.lookup().lookupClass().getSimpleName());

	private static volatile QueryBounds current;

	private final double[] perQuery;
	private final double total;

	private QueryBounds(double[] perQuery) {
		this.perQuery = perQuery;
		double sum = 0;
		for (double v : perQuery) {
			sum += v;
		}
		this.total = Math.max(sum, 1e-12);
	}

	/** Bounds of the run in progress (set by the optimizer), or {@code null}. */
	public static QueryBounds current() {
		return current;
	}

	public static void setCurrent(QueryBounds bounds) {
		current = bounds;
	}

	public double getTotal() {
		return total;
	}

	/** Worst-case cost of query {@code i} (workload order). */
	public double getQuery(int i) {
		return i >= 0 && i < perQuery.length ? perQuery[i] : total / Math.max(perQuery.length, 1);
	}

	private static String memoKey;
	private static QueryBounds memo;

	/** {@link #compute}, memoised for the last (schema, workload) pair. */
	public static synchronized QueryBounds forRun(String schemaPath, String workloadPath) throws Exception {
		String key = schemaPath + "\u0000" + workloadPath;
		if (!key.equals(memoKey)) {
			memo = compute(schemaPath, workloadPath);
			memoKey = key;
		}
		return memo;
	}

	/** Compute the bounds for a schema and workload (builds a temporary graph). */
	public static QueryBounds compute(String schemaPath, String workloadPath) throws Exception {
		File dir = new File(Const.HG_LOCATION_BASE, "bounds-" + UUID.randomUUID());
		HyperGraph graph = new HyperGraph(dir.getAbsolutePath());
		try {
			LoadGraph.LoadBaseFromJSONFile(schemaPath, graph);
			List<HGHandle> firstLevels = new ArrayList<>();
			for (Atom entity : Graphoperations.getClassAtomList(graph)) {
				HGHandle root = graph.getHandle(entity);
				List<HGHandle> elements = new ArrayList<>();
				elements.add(root);
				elements.addAll(Graphoperations.getAttributesClass(graph, root));
				elements.addAll(Graphoperations.getAttributeRelsofClass(graph, root));
				for (Relationship r : Graphoperations.getAtomClassRelList(graph, root)) {
					HGHandle other = r.getTargetAt(0).equals(root) ? r.getTargetAt(1) : r.getTargetAt(0);
					elements.add(other);
					elements.add(graph.getHandle(r));
				}
				HGHandle doc = Graphoperations.addHyperedgetoGraph(graph, entity.getName() + "Doc",
						HyperedgeTypeEnum.SecondLevel, elements.toArray(new HGHandle[0]));
				firstLevels.add(Graphoperations.addHyperedgetoGraph(graph, entity.getName() + "Col",
						HyperedgeTypeEnum.FirstLevel, doc));
			}
			Graphoperations.addHyperedgetoGraph(graph, "design", HyperedgeTypeEnum.Database_Doc,
					firstLevels.toArray(new HGHandle[0]));

			new GenerateMetadata().setSizeandMultipliers(graph);
			ArrayList<Pair<Double, ArrayList<Atom>>> workload = FileReaderWriter.getWorkload(graph, workloadPath);
			QueryFrequencies freq = QueryCalculator.CalculateFrequency(workload, graph);

			double[] costs = new double[workload.size()];
			double maxAnswered = 0;
			int i = 0;
			for (Pair<ArrayList<Atom>, java.util.HashMap<Hyperedge, Map<Atom, Double>>> q : freq.getQueryFrequencies()) {
				double c = 0;
				for (Map<Atom, Double> m : q.getSecond().values()) {
					for (double v : m.values()) {
						c += v;
					}
				}
				costs[i] = c;
				if (!freq.getUnanswered().contains(i)) {
					maxAnswered = Math.max(maxAnswered, c);
				}
				i++;
			}
			for (int u : freq.getUnanswered()) {
				costs[u] = maxAnswered > 0 ? maxAnswered : 1.0;
			}
			QueryBounds b = new QueryBounds(costs);
			logger.info("query cost bound " + b.getTotal());
			return b;
		} finally {
			graph.close();
			FileUtils.deleteQuietly(dir);
		}
	}
}
