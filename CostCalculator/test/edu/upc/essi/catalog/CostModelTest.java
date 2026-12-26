package edu.upc.essi.catalog;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import java.io.File;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.file.Files;
import java.util.HashMap;

import org.hypergraphdb.HyperGraph;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

import edu.upc.essi.catalog.core.constructs.Atom;
import edu.upc.essi.catalog.core.constructs.Hyperedge;
import edu.upc.essi.catalog.cost.CostResult;
import edu.upc.essi.catalog.cost.QueryBounds;
import edu.upc.essi.catalog.metadata.GenerateMetadata;
import edu.upc.essi.catalog.ops.GraphRegistry;
import edu.upc.essi.catalog.ops.Graphoperations;
import edu.upc.essi.catalog.optimizer.CostCalculator;

/**
 * Cost model on the paper's designs. Expected values are computed by hand (storage) and by the
 * Python rewrite (python-rewrite branch, tests/test_cost.py and `docdesign evaluate`), which uses
 * the same model after the fixes on this branch.
 */
class CostModelTest {
	static final double MB = 1_000_000;
	static final double RAW = 1_297_000_056; // sum over entities of (id + attributes) * count
	static File dir;

	@BeforeAll
	static void setUp() throws Exception {
		dir = Files.createTempDirectory("docdesign-test").toFile();
	}

	@AfterAll
	static void tearDown() {
		GraphRegistry.releaseAllExcept();
		GraphRegistry.delete(dir.getPath());
	}

	static Hyperedge collectionWithRoot(HyperGraph g, String root) {
		for (Hyperedge fl : Graphoperations.getAllFirstLevels(g)) {
			Hyperedge doc = g.get(fl.findAll().get(0));
			if (((Atom) g.get(doc.getRoot())).getName().equals(root)) {
				return fl;
			}
		}
		throw new AssertionError("no collection rooted at " + root);
	}

	@Test
	void table7StorageAndMultipliers() throws Exception {
		HyperGraph g = Designs.table7(dir);
		new GenerateMetadata().setSizeandMultipliers(g);
		Hyperedge product = collectionWithRoot(g, "P_ID");
		HashMap<Atom, Double> m = product.getMultipliers();
		// multiplicities follow the declared direction: 3 bids and 2 comments per product
		assertEquals(7_500_000, m.get(new Atom("B_ID")), 1e-6);
		assertEquals(5_000_000, m.get(new Atom("C_ID")), 1e-6);
		// U_ID stored in products, bids and comments is summed
		assertEquals(2_500_000 + 7_500_000 + 5_000_000, m.get(new Atom("U_ID")), 1e-6);

		double storage = 0;
		for (Hyperedge fl : Graphoperations.getAllFirstLevels(g)) {
			storage += fl.getSize();
		}
		// raw - region collection + embedded region (14 B) and its "REGION" key (6 B) per user
		// + U_ID references in products/bids/comments + "BIDS"/"COMMENTS" keys per product
		double expected = RAW - 56 + 14 * 500_000 + 6 * 500_000 + 4 * (2.5 + 7.5 + 5) * MB + (4 + 8) * 2.5 * MB;
		assertEquals(expected, storage, 1e-3);
		assertEquals(1_397_000_000, storage, 1e-3); // Python: 1397000000.0
	}

	@Test
	void listing1Storage() throws Exception {
		HyperGraph g = Designs.listing1(dir);
		new GenerateMetadata().setSizeandMultipliers(g);
		double storage = 0;
		for (Hyperedge fl : Graphoperations.getAllFirstLevels(g)) {
			storage += fl.getSize();
		}
		assertEquals(RAW + (2 + 20 + 30 + 10 + 20 + 20 + 30) * MB, storage, 1e-3); // Python: 1429000056.0
	}

	@Test
	void queryBoundMatchesPython() throws Exception {
		assertEquals(518.874027472, QueryBounds.compute(Designs.SCHEMA, Designs.WORKLOAD).getTotal(), 1e-6);
	}

	static boolean solverRunning() {
		try {
			HttpURLConnection c = (HttpURLConnection) new URL("http://127.0.0.1:5000/").openConnection();
			c.setConnectTimeout(500);
			return c.getResponseCode() == 200;
		} catch (Exception e) {
			return false;
		}
	}

	/** Needs the solver service: python data/python/API.py */
	@Test
	void queryCostsMatchPython() throws Exception {
		assumeTrue(solverRunning(), "solver service not running");
		QueryBounds.setCurrent(QueryBounds.forRun(Designs.SCHEMA, Designs.WORKLOAD));
		CostResult t7 = CostCalculator.calculateCost(Designs.table7(dir));
		CostResult l1 = CostCalculator.calculateCost(Designs.listing1(dir));
		double q7 = t7.getQueryCosts().stream().mapToDouble(Double::doubleValue).sum();
		double q1 = l1.getQueryCosts().stream().mapToDouble(Double::doubleValue).sum();
		assertEquals(12, t7.getQueryCosts().size());
		assertEquals(18.374740984117473, q7, 1e-4); // Python `docdesign evaluate` on table7.json
		assertEquals(22.252, q1, 1e-3);
	}
}
