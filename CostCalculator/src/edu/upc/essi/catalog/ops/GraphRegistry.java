package edu.upc.essi.catalog.ops;

import java.io.File;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Iterator;
import java.util.List;

import org.apache.commons.io.FileUtils;
import org.hypergraphdb.HyperGraph;

/**
 * Tracks the HyperGraphDB databases created during a search so the ones that are no longer
 * needed can be closed and deleted.
 *
 * Every candidate design is a separate database. They used to stay open (with their files,
 * threads and caches) until the JVM exited and were never deleted.
 */
public final class GraphRegistry {
	private static final List<HyperGraph> GRAPHS = new ArrayList<>();

	private GraphRegistry() {
	}

	public static synchronized HyperGraph register(HyperGraph graph) {
		GRAPHS.add(graph);
		return graph;
	}

	/** Stop tracking a graph (the caller becomes responsible for it). */
	public static synchronized void forget(HyperGraph graph) {
		GRAPHS.remove(graph);
	}

	/** Close a graph and delete its directory. */
	public static synchronized void release(HyperGraph graph) {
		GRAPHS.remove(graph);
		closeAndDelete(graph);
	}

	/** Close and delete every tracked graph except {@code keep}. */
	public static synchronized void releaseAllExcept(HyperGraph... keep) {
		List<HyperGraph> keeping = Arrays.asList(keep);
		for (Iterator<HyperGraph> it = GRAPHS.iterator(); it.hasNext(); ) {
			HyperGraph g = it.next();
			if (!keeping.contains(g)) {
				it.remove();
				closeAndDelete(g);
			}
		}
	}

	public static synchronized int size() {
		return GRAPHS.size();
	}

	/** Delete the directory of a (closed) graph. */
	public static void delete(String location) {
		if (location != null) {
			FileUtils.deleteQuietly(new File(location));
		}
	}

	private static void closeAndDelete(HyperGraph graph) {
		try {
			if (graph.isOpen()) {
				graph.close();
			}
		} catch (RuntimeException e) {
			// already closed or broken: still try to delete it
		}
		delete(graph.getLocation());
	}
}
