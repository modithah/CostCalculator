package edu.upc.essi.catalog;

import java.io.File;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.UUID;

import org.hypergraphdb.HGHandle;
import org.hypergraphdb.HyperGraph;

import edu.upc.essi.catalog.core.constructs.Relationship;
import edu.upc.essi.catalog.enums.HyperedgeTypeEnum;
import edu.upc.essi.catalog.loaders.LoadGraph;
import edu.upc.essi.catalog.ops.GraphRegistry;
import edu.upc.essi.catalog.ops.Graphoperations;

/**
 * Builds fixed RUBiS designs from the paper (the same ones as the Python rewrite's
 * tests/fixtures), so their costs can be checked against hand-computed and Python values.
 * Key names are the entity labels, as in the Python version.
 */
public final class Designs {
	public static final String SCHEMA = "data/schemas/rubis/rubis.json";
	public static final String WORKLOAD = "data/schemas/rubis/workload.json";

	private final HyperGraph g;

	private Designs(HyperGraph g) {
		this.g = g;
	}

	public static HyperGraph newRubisGraph(File baseDir) {
		HyperGraph g = GraphRegistry.register(
				new HyperGraph(new File(baseDir, UUID.randomUUID().toString()).getAbsolutePath()));
		LoadGraph.LoadBaseFromJSONFile(SCHEMA, g);
		return g;
	}

	private HGHandle atom(String name) {
		return Graphoperations.getAtomByName(g, name);
	}

	private HGHandle rel(String a, String b) {
		return Graphoperations.getRelationshipByNameAtoms(g, a + "and" + b, atom(a), atom(b));
	}

	/** Root, its attributes (with their has-relationships), then the given extra elements. */
	private HGHandle[] entity(String id, HGHandle... extra) {
		List<HGHandle> out = new ArrayList<>();
		out.add(atom(id));
		out.addAll(Graphoperations.getAttributesClass(g, atom(id)));
		out.addAll(Graphoperations.getAttributeRelsofClass(g, atom(id)));
		out.addAll(Arrays.asList(extra));
		return out.toArray(new HGHandle[0]);
	}

	private HGHandle struct(String name, HGHandle... elements) throws Exception {
		return Graphoperations.addHyperedgetoGraph(g, name, HyperedgeTypeEnum.Struct, elements);
	}

	private HGHandle list(String name, String a, String b, HGHandle struct) throws Exception {
		return Graphoperations.addSetHyperedgetoGraph(g, name, (Relationship) g.get(rel(a, b)), struct);
	}

	private void collections(HGHandle[]... docs) throws Exception {
		List<HGHandle> firstLevels = new ArrayList<>();
		int i = 0;
		for (HGHandle[] doc : docs) {
			HGHandle top = Graphoperations.addHyperedgetoGraph(g, "doc" + i, HyperedgeTypeEnum.SecondLevel, doc);
			firstLevels.add(Graphoperations.addHyperedgetoGraph(g, "col" + i, HyperedgeTypeEnum.FirstLevel, top));
			i++;
		}
		Graphoperations.addHyperedgetoGraph(g, "design", HyperedgeTypeEnum.Database_Doc,
				firstLevels.toArray(new HGHandle[0]));
	}

	/** Paper Table 7: USER embeds REGION; PRODUCT holds lists of BIDS and COMMENTS. */
	public static HyperGraph table7(File baseDir) throws Exception {
		HyperGraph g = newRubisGraph(baseDir);
		Designs d = new Designs(g);
		HGHandle region = d.struct("REGION", d.entity("R_ID"));
		HGHandle bid = d.struct("BID", d.entity("B_ID", d.atom("U_ID"), d.rel("U_ID", "B_ID")));
		HGHandle comment = d.struct("COMMENT", d.entity("C_ID", d.atom("U_ID"), d.rel("U_ID", "C_ID")));
		d.collections(
				d.entity("U_ID", d.rel("R_ID", "U_ID"), region),
				d.entity("P_ID", d.atom("U_ID"), d.rel("U_ID", "P_ID"),
						d.list("BIDS", "P_ID", "B_ID", bid), d.list("COMMENTS", "P_ID", "C_ID", comment)));
		return g;
	}

	/** Paper Listing 1: one collection per entity with references. */
	public static HyperGraph listing1(File baseDir) throws Exception {
		HyperGraph g = newRubisGraph(baseDir);
		Designs d = new Designs(g);
		d.collections(
				d.entity("R_ID"),
				d.entity("U_ID", d.atom("R_ID"), d.rel("R_ID", "U_ID")),
				d.entity("P_ID", d.atom("C_ID"), d.atom("B_ID"), d.atom("U_ID"), d.rel("P_ID", "C_ID"),
						d.rel("P_ID", "B_ID"), d.rel("U_ID", "P_ID")),
				d.entity("C_ID", d.atom("U_ID"), d.atom("P_ID"), d.rel("U_ID", "C_ID"), d.rel("P_ID", "C_ID")),
				d.entity("B_ID", d.atom("U_ID"), d.rel("U_ID", "B_ID")));
		return g;
	}
}
