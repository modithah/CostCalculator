package edu.upc.essi.catalog.constants;

import java.io.File;

import org.hypergraphdb.HyperGraph;

/**
 * Locations used by the optimizer.
 *
 * Every value can be overridden with a system property ({@code -Ddocdesign.schema=...}) or an
 * environment variable ({@code DOCDESIGN_SCHEMA=...}). The defaults work from the
 * {@code CostCalculator/} directory on any OS (they used to be hard-coded Windows paths).
 */
public final class Const {

	private Const() {
	}

	private static String setting(String key, String fallback) {
		String value = System.getProperty("docdesign." + key);
		if (value == null || value.isEmpty()) {
			value = System.getenv("DOCDESIGN_" + key.toUpperCase());
		}
		return value == null || value.isEmpty() ? fallback : value;
	}

	/** ER schema to optimise. */
	public static final String SCHEMA_LOCATION = setting("schema", "data/schemas/rubis/rubis.json");
	/** Workload matching {@link #SCHEMA_LOCATION}. */
	public static final String WL_LOCATION = setting("workload", "data/schemas/rubis/workload.json");

	/** Directory under which HyperGraphDB databases are created. */
	public static final String HG_LOCATION_BASE = setting("hgdir",
			new File(System.getProperty("java.io.tmpdir"), "docdesign-hg").getPath()) + File.separator;
	public static final String HG_LOCATION_BOOK = HG_LOCATION_BASE + "2";
	public static final String HG_LOCATION = HG_LOCATION_BASE + "estocada";
	public static final String HG_LOCATION2 = HG_LOCATION_BASE + "tpcc";
	public static final String DESIGN_LOCATION = setting("designs", HG_LOCATION_BASE + "designs")
			+ File.separator;
	/** Upload directory of the web server. */
	public static final String UPLOAD_LOCATION = setting("uploads", HG_LOCATION_BASE + "upload");
	/** Where the generated GEKKO model is written; API.py reads the same DOCDESIGN_SOLVER_SCRIPT. */
	public static final String SOLVER_SCRIPT = setting("solver_script", "data/python/solve.py");
	/** URL of the Python solver service ({@code data/python/API.py}). */
	public static final String SOLVER_URL = setting("solver",
			"http://127.0.0.1:5000/api/v1/resources/books/all");

	/** Loss weights: query cost, storage size, depth, heterogeneity. */
	public static final double[] WEIGHTS = parseWeights(setting("weights", "0.8,0.1,0.05,0.05"));
	/** Restarts in a row without improvement before shotgun hill climbing stops. */
	public static final int PATIENCE = Integer.parseInt(setting("patience", "30"));

	private static double[] parseWeights(String text) {
		String[] parts = text.split(",");
		if (parts.length != 4) {
			throw new IllegalArgumentException("docdesign.weights must be 'query,size,depth,heterogeneity'");
		}
		double[] w = new double[4];
		for (int i = 0; i < 4; i++) {
			w[i] = Double.parseDouble(parts[i].trim());
		}
		return w;
	}

	private static HyperGraph graph;

	/**
	 * The shared graph at {@link #HG_LOCATION_BOOK}, opened on first use. (It used to be opened,
	 * and locked, as soon as this class was loaded.)
	 */
	public static synchronized HyperGraph graph() {
		if (graph == null) {
			graph = new HyperGraph(HG_LOCATION_BOOK);
		}
		return graph;
	}
}
