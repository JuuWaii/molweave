"""Build an offline ZIP from the committed application and checked archives."""

import argparse
import json
import posixpath
import re
import stat
import subprocess
import sys
import tarfile
from hashlib import sha256
from pathlib import Path, PurePosixPath, PureWindowsPath
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import inputs
import wheels

TARGETS = ("source", *inputs.TARGETS)
OUTPUT = inputs.ROOT / "dist/bundles"
MODULES = (
    "visual",
    "chemistry",
    "literature",
    "compute",
    "solid",
    "ensemble",
    "assistant",
    "cnjournals",
    "bibliography",
    "curation",
)
PROJECT_URL = "https://github.com/JuuWaii/molweave"
LICENSE_ID = "LicenseRef-MolWeave-NC-Attribution-1.0"
PUBLIC_FILES = ("LICENSE", "NOTICE", "CITATION.cff")
ROOT_READMES = ("README.md", "README_AI.md", "MANUAL.md", "AI_MANUAL.md")
CATALOG = "molweave/literature/catalog.json"
METHOD_READER = "molweave/literature/method_clues.mjs"
IR_COMPARE = "molweave/compute/ir_compare.mjs"
TASK_FINDER = "molweave/task_finder.mjs"
STUDY_ROUTES = "molweave/study_routes.mjs"
FINDER_IMAGE = "docs/finder.png"
GUIDE_IMAGES = (FINDER_IMAGE, "docs/first-project.png", "docs/workbench.png")
LOCAL_MODULES = {
    "/assets/method-clues.mjs": METHOD_READER,
    "/assets/ir-compare.mjs": IR_COMPARE,
    "/assets/task-finder.mjs": TASK_FINDER,
    "/assets/study-routes.mjs": STUDY_ROUTES,
}
REQUIRED = {
    *ROOT_READMES,
    *PUBLIC_FILES,
    *LOCAL_MODULES.values(),
    *GUIDE_IMAGES,
    "web/assets/finder.js",
    "web/assets/study-routes.js",
    "web/assets/report-check.js",
    "web/assets/mrc-handoff.js",
    "web/assets/mrc-view.js",
    "web/assets/search-summary.js",
    "web/assets/screening-decisions.js",
    "web/assets/screening-library.js",
    "web/assets/screening-receive.js",
    "web/assets/mrc-field.js",
    "web/assets/mrc-plots.js",
    "web/assets/mrc-mesh.js",
    "web/assets/mrc-worker.js",
    "molweave/mrc_handoff.py",
    "molweave/visual/mrc.py",
    "molweave/report_check.py",
    "molweave/screening_library.py",
    "molweave/screening_receive.py",
    "molweave/_report_zip.py",
    "molweave/method_reader.py",
    "web/assets/method-reader.js",
    "molweave/assistant/_protocol.py",
    "molweave/assistant/_results.py",
    "molweave/assistant/_transport.py",
    "molweave/bibliography/_bibtex.py",
    "molweave/bibliography/_csl.py",
    "molweave/bibliography/_gb_journal.py",
    "molweave/bibliography/_wos.py",
    "molweave/bibliography/_review.py",
    "molweave/bibliography/_normalize.py",
    "molweave/bibliography/_tagged.py",
    "molweave/chemistry/tight_binding.py",
    "molweave/chemistry/alpb.py",
    "molweave/chemistry/distance.py",
    "molweave/chemistry/relaxation.py",
    "molweave/chemistry/frequencies.py",
    "molweave/curation/_fields.py",
    "molweave/curation/requirements.txt",
    "molweave/cnjournals/_catalog.py",
    "molweave/cnjournals/_dates.py",
    "molweave/cnjournals/_online.py",
    "molweave/cnjournals/_query.py",
    "molweave/literature/_openalex.py",
    "molweave/literature/records.py",
    "molweave/literature/csl.py",
    "molweave/difference.py",
    "molweave/difference_line.py",
    "molweave/difference_plot.py",
    "molweave/compute/_worker.py",
    "molweave/compute/_water.py",
    "molweave/compute/_difference.py",
    "molweave/compute/_esp.py",
    "molweave/compute/_li_basis.py",
    "molweave/compute/_frontier.py",
    "molweave/compute/_esp_worker.py",
    "molweave/compute/_li_basis_worker.py",
    "molweave/compute/_frontier_worker.py",
    "molweave/frontier.py",
    "molweave/esp_export.py",
    "molweave/powder.py",
    "molweave/xrd.py",
    "molweave/xrd_records.py",
    "molweave/xrd_export.py",
    "molweave/compute/_it92.py",
    "molweave/compute/_it92_worker.py",
    "web/assets/xrd.js",
    "web/assets/xrd-view.js",
    "web/assets/xrd-plot.js",
    "molweave/frontier_export.py",
    "molweave/li_basis_export.py",
    "molweave/li_basis_pair.py",
    "molweave/li_basis_receive.py",
    "molweave/li_basis_review.py",
    "molweave/li_pair_review.py",
    "molweave/frontier_records.py",
    "web/assets/esp.js",
    "web/assets/pyscf-task.js",
    "web/assets/frontier.js",
    "web/assets/esp-plot.js",
    "web/assets/frontier-plot.js",
    "web/assets/esp-view.js",
    "web/assets/frontier-view.js",
    "molweave/research_doc.py",
    "molweave/ranking_impact.py",
    "molweave/literature/rank_changes.py",
    "web/assets/rank-preview.js",
    "molweave/research_sources.py",
    "molweave/research_runs.py",
    "molweave/research_ooxml.py",
    "web/assets/research-doc.js",
    "molweave/compute/_xtb.py",
    "molweave/compute/_alpb.py",
    "molweave/compute/_alpb_worker.py",
    "molweave/compute/_media.py",
    "molweave/compute/_distance.py",
    "molweave/compute/_xtb_worker.py",
    "molweave/compute/_opt_worker.py",
    "molweave/compute/_neb.py",
    "molweave/compute/_curvature.py",
    "molweave/compute/_minimum_modes.py",
    "molweave/compute/_neb_worker.py",
    "molweave/compute/_path_checks.py",
    "molweave/compute/_path_budget.py",
    "molweave/compute/_freq_worker.py",
    "molweave/compute/_frequencies.py",
    "molweave/compute/_harmonic.py",
    "molweave/compute/_optimize.py",
    "molweave/compute/requirements-xtb.txt",
    "molweave/literature/query.py",
    "molweave/literature/byline.py",
    "molweave/literature/matching.py",
    "molweave/examples.py",
    "molweave/batches.py",
    "molweave/distance.py",
    "molweave/solvation.py",
    "molweave/media.py",
    "molweave/project_indexes.py",
    "molweave/evidence_compare.py",
    "molweave/literature/comparison.py",
    "molweave/merged_library.py",
    "molweave/literature/merged.py",
    "molweave/isotopes.py",
    "molweave/infrared.py",
    "molweave/xtb_thermo.py",
    "molweave/xtb_pair.py",
    "molweave/xtb_pair_index.py",
    "molweave/xtb_pair_export.py",
    "molweave/compute/_rrho_pair.py",
    "molweave/compute/_xtb_pbe0.py",
    "molweave/xtb_pbe0.py",
    "molweave/xtb_pbe0_api.py",
    "molweave/xtb_pbe0_store.py",
    "molweave/xtb_pbe0_export.py",
    "molweave/infrared_export.py",
    "molweave/xtb_thermo_export.py",
    "molweave/compute/_infrared.py",
    "molweave/g09_vibrations.py",
    "molweave/g09_optimization.py",
    "molweave/g09_pair.py",
    "molweave/g09_review.py",
    "molweave/g09_combined.py",
    "molweave/g09_input.py",
    "molweave/g09_combined_export.py",
    "molweave/compute/_g09_combined.py",
    "molweave/compute/_g09_input.py",
    "molweave/g09_thermo.py",
    "molweave/g09_thermo_export.py",
    "molweave/compute/_g09_thermo.py",
    "molweave/compute/_g09_thermo_table.py",
    "molweave/compute/_g09_thermo_balance.py",
    "molweave/compute/_g09_rrho.py",
    "molweave/compute/_rrho.py",
    "molweave/g09_pair_export.py",
    "molweave/compute/_g09_pair.py",
    "molweave/compute/_g09_alignment.py",
    "molweave/g09_opt_export.py",
    "molweave/compute/_g09_optimization.py",
    "molweave/periodic_rdf.py",
    "molweave/lammps_msd.py",
    "molweave/msd_export.py",
    "molweave/ensemble/msd.py",
    "molweave/ensemble/lammps_dump.py",
    "molweave/ensemble/rdf_neighbors.py",
    "molweave/rdf_neighbor_export.py",
    "molweave/rdf_export.py",
    "molweave/ensemble/rdf.py",
    "molweave/g09_vibration_export.py",
    "molweave/compute/_g09_vibrations.py",
    "molweave/compute/_g09_vibration_table.py",
    "molweave/isotope_export.py",
    "molweave/media_export.py",
    "molweave/media_records.py",
    "molweave/library.py",
    "molweave/measurements.py",
    "molweave/trajectory_batch.py",
    "molweave/retrieval.py",
    "molweave/relaxation.py",
    "molweave/frequencies.py",
    "molweave/ensemble/_batch.py",
    "molweave/ensemble/_alpb.py",
    "molweave/ensemble/_alpb_plots.py",
    "molweave/ensemble/_distance.py",
    "molweave/ensemble/_relax_plots.py",
    "molweave/ensemble/_frequency_plots.py",
    "molweave/ensemble/_frequency_data.py",
    "molweave/ensemble/_frequencies.py",
    "molweave/ensemble/_relaxation.py",
    "molweave/chemistry/batch.py",
    "molweave/cnjournals/_crossref.py",
    "molweave/ensemble/_comparison.py",
    "molweave/ensemble/_measurements.py",
    "molweave/ensemble/_measurement_plots.py",
    "web/assets/batch.js",
    "web/assets/alpb.js",
    "web/assets/evidence-matrix.js",
    "web/assets/lammps-msd.js",
    "web/assets/lammps-msd-view.js",
    "web/assets/periodic-rdf.js",
    "web/assets/lammps-dump.js",
    "web/assets/rdf-neighbors.js",
    "web/assets/rdf-view.js",
    "web/assets/matrix-view.js",
    "web/assets/merged-library.js",
    "web/assets/merged-view.js",
    "web/assets/isotopes.js",
    "web/assets/infrared.js",
    "web/assets/xtb-thermo.js",
    "web/assets/xtb-pair.js",
    "web/assets/xtb-pbe0.js",
    "web/assets/xtb-thermo-view.js",
    "web/assets/xtb-pair-view.js",
    "web/assets/xtb-pbe0-view.js",
    "web/assets/infrared-view.js",
    "web/assets/ir-compare.js",
    "web/assets/ir-compare-view.js",
    "web/assets/g09-vibrations.js",
    "web/assets/g09-opt.js",
    "web/assets/g09-pair.js",
    "web/assets/g09-pair-view.js",
    "web/assets/g09-combined.js",
    "web/assets/g09-input.js",
    "web/assets/g09-combined-view.js",
    "web/assets/g09-input-view.js",
    "web/assets/g09-thermo.js",
    "web/assets/g09-thermo-view.js",
    "web/assets/g09-opt-view.js",
    "web/assets/g09-modes-view.js",
    "web/assets/isotope-view.js",
    "web/assets/solvents.js",
    "web/assets/solvent-view.js",
    "web/assets/citation.js",
    "web/assets/catalog.js",
    "web/assets/curation.js",
    "web/assets/distance.js",
    "web/assets/geometry-series.js",
    "web/assets/trajectory.js",
    "web/assets/trajectory-batch.js",
    "web/assets/csl.js",
    "web/assets/journal.js",
    "web/assets/import-review.js",
    "web/assets/domestic-dates.js",
    "web/assets/lithium.js",
    "web/assets/li-cp.js",
    "web/assets/li-basis.js",
    "web/assets/li-receive.js",
    "web/assets/li-pair.js",
    "web/assets/li-comparison.js",
    "web/assets/terms.js",
    "web/assets/neighbors.js",
    "web/assets/neighbor-view.js",
    "web/assets/neighbor-figure.js",
    "web/assets/neighbor-structure.js",
    "web/assets/checklist.js",
    "web/assets/questions.js",
    "web/assets/surface-plan.js",
    "web/assets/byline-review.js",
    "web/assets/chemical-hits.js",
    "web/assets/site-energy.js",
    "web/assets/site-receive.js",
    "web/assets/site-methods.js",
    "web/assets/site-grid.js",
    "web/assets/site-grid-run.js",
    "web/assets/doi-finder.js",
    "web/assets/doi-file.js",
    "web/assets/preview-leave.js",
    "web/assets/site-grid-compare.js",
    "web/assets/complete-model.js",
    "web/assets/focus-screen.js",
    "web/assets/sibling-energy.js",
    "web/assets/sibling-geometry.js",
    "web/assets/metal-spin.js",
    "web/assets/metal-pair.js",
    "web/assets/metal-compare.js",
    "web/assets/journal-retry.js",
    "web/assets/doi-compare.js",
    "web/assets/bib-return.js",
    "web/assets/bib-files.js",
    "web/assets/path-seed.js",
    "web/assets/path-neb.js",
    "web/assets/path-curvature.js",
    "web/assets/path-descent.js",
    "web/assets/path-replay.js",
    "web/assets/end-replay.js",
    "web/assets/path-exchange.js",
    "web/assets/path-pbe0.js",
    "web/assets/path-pbe0-view.js",
    "web/assets/path-pbe0-data.js",
    "web/assets/path-energy.js",
    "web/assets/path-g09.js",
    "web/assets/path-g09-data.js",
    "web/assets/path-g09-view.js",
    "web/assets/path-match.js",
    "web/assets/reference-updates.js",
    "web/assets/path-match-data.js",
    "web/assets/path-match-view.js",
    "web/assets/path-minima.js",
    "web/assets/path-budget.js",
    "web/assets/path-seed-view.js",
    "web/assets/path-neb-view.js",
    "web/assets/path-curvature-view.js",
    "web/assets/path-descent-view.js",
    "web/assets/path-replay-view.js",
    "web/assets/path-minima-view.js",
    "web/assets/reference-day.js",
    "web/assets/search-guide.js",
    "web/assets/search-returns.js",
    "web/assets/geometry-view.js",
    "web/assets/grid.js",
    "web/assets/kpoints.js",
    "web/assets/volume.js",
    "web/assets/releases.js",
    "web/assets/grid-import.js",
    "web/assets/trace.js",
    "web/assets/trace-compare.js",
    "web/assets/difference.js",
    "web/assets/difference-line.js",
    "web/assets/difference-line-plot.js",
    "web/assets/difference-plot.js",
    "web/assets/trace-files.js",
    "web/assets/trace-review.js",
    "molweave/reference_trace.py",
    "molweave/reference_updates.py",
    "molweave/literature/updates.py",
    "molweave/literature/trace.py",
    "web/assets/citing.js",
    "web/assets/journals.js",
    "web/assets/journal-crossref.js",
    "web/assets/journal-favorites.js",
    "web/assets/molfile.js",
    "web/assets/pubchem.js",
    "web/assets/assembly.js",
    "web/assets/neutral-cp.js",
    "web/assets/sdf-group.js",
    "web/assets/frame-project.js",
    "web/assets/frame-energy.js",
    "web/assets/frame-geometry.js",
    "web/assets/force-map.js",
    "web/assets/force-view.js",
    "web/assets/periodic-map.js",
    "web/assets/periodic-neighbors.js",
    "web/assets/sdf-origin.js",
    "web/assets/stored.js",
    "web/assets/reading.js",
    "web/assets/conformer-pbe0.js",
    "web/assets/conformer-job.js",
    "web/assets/torsion.js",
    "web/assets/torsion-view.js",
    "web/assets/torsion-point.js",
    "web/assets/conformer-g09.js",
    "web/assets/conformer-source.js",
    "molweave/gaussian_exchange.py",
    "molweave/gaussian_report.py",
    "molweave/gaussian_records.py",
    "molweave/compute/_g09_exchange.py",
    "molweave/compute/_g09_print.py",
    "molweave/conformer_source.py",
    "molweave/conformer_pbe0.py",
    "molweave/conformer_records.py",
    "molweave/conformer_report.py",
    "molweave/torsion.py",
    "molweave/torsion_records.py",
    "molweave/torsion_report.py",
    "molweave/torsion_point.py",
    "molweave/torsion_followup.py",
    "molweave/compute/_torsion.py",
    "molweave/compute/_torsion_point.py",
    "molweave/compute/_conformer.py",
    "molweave/compute/_conformer_worker.py",
    "molweave/reading.py",
    "molweave/assistant/reading.py",
    "molweave/literature/reading.py",
    "molweave/literature/stored.py",
    "molweave/curation/stored.py",
    "molweave/citing_works.py",
    "molweave/journal_lookup.py",
    "molweave/import_review.py",
    "molweave/citing_report.py",
    "molweave/literature/citing.py",
    "molweave/literature/journals.py",
    "molweave/literature/crossref_journals.py",
    "molweave/journal_favorites.py",
    "molweave/molfile.py",
    "molweave/sdf_group.py",
    "molweave/frame_project.py",
    "molweave/frame_energies.py",
    "molweave/frame_geometry.py",
    "molweave/frame_geometry_export.py",
    "molweave/periodic_images.py",
    "molweave/force_records.py",
    "molweave/forces.py",
    "molweave/site_energy.py",
    "molweave/site_energy_export.py",
    "molweave/site_receive.py",
    "molweave/site_report.py",
    "molweave/site_methods.py",
    "molweave/site_grid.py",
    "molweave/site_grid_files.py",
    "molweave/site_grid_local.py",
    "molweave/site_grid_compare.py",
    "molweave/complete_model.py",
    "molweave/focus_screen.py",
    "molweave/sibling_energy.py",
    "molweave/sibling_geometry.py",
    "molweave/metal_spin.py",
    "molweave/metal_pair.py",
    "molweave/metal_compare.py",
    "molweave/journal_retry.py",
    "molweave/literature/_europe_doi.py",
    "molweave/bib_return.py",
    "molweave/bib_files.py",
    "molweave/path_arc.py",
    "molweave/path_geometry.py",
    "molweave/path_report.py",
    "molweave/path_seed.py",
    "molweave/path_neb.py",
    "molweave/path_curvature.py",
    "molweave/path_descent.py",
    "molweave/path_minima.py",
    "molweave/path_replay.py",
    "molweave/end_replay.py",
    "molweave/path_exchange.py",
    "molweave/path_pbe0.py",
    "molweave/path_pbe0_runner.py",
    "molweave/path_pbe0_report.py",
    "molweave/compute/_g09_path.py",
    "molweave/path_g09.py",
    "molweave/path_g09_report.py",
    "molweave/_path_upload.py",
    "molweave/path_match.py",
    "molweave/path_match_audit.py",
    "molweave/path_match_report.py",
    "molweave/path_neb_report.py",
    "molweave/path_curvature_report.py",
    "molweave/path_descent_report.py",
    "molweave/path_minima_report.py",
    "molweave/path_replay_figure.py",
    "molweave/end_replay_figure.py",
    "molweave/path_neb_runner.py",
    "molweave/path_curvature_runner.py",
    "molweave/path_descent_runner.py",
    "molweave/path_minima_runner.py",
    "molweave/path_replay_audit.py",
    "molweave/end_replay_audit.py",
    "molweave/bibliography/delivery.py",
    "molweave/bibliography/handoff.py",
    "molweave/reference_day.py",
    "molweave/metal_compare_files.py",
    "molweave/metal_compare_plot.py",
    "molweave/metal_pair_api.py",
    "molweave/metal_pair_store.py",
    "molweave/compute/_metal_pair.py",
    "molweave/compute/_metal_worker.py",
    "molweave/metal_spin_api.py",
    "molweave/metal_spin_files.py",
    "molweave/metal_spin_plot.py",
    "molweave/sibling_geometry_plot.py",
    "molweave/sibling_energy_files.py",
    "molweave/site_grid_compare_files.py",
    "molweave/site_grid_store.py",
    "molweave/solid/_site_grid.py",
    "molweave/doi_finder.py",
    "molweave/literature/doi_finder.py",
    "molweave/literature/doi_file.py",
    "molweave/force_export.py",
    "molweave/structure_evidence.py",
    "molweave/periodic_neighbors.py",
    "molweave/periodic_export.py",
    "molweave/review_archive.py",
    "molweave/compute/_frame_point.py",
    "molweave/frame_origin.py",
    "molweave/trajectory_source.py",
    "molweave/sdf_origin.py",
    "molweave/molfile_import.py",
    "molweave/pubchem.py",
    "molweave/assembly.py",
    "molweave/assembly_geometry.py",
    "molweave/chemistry/neutral_cp.py",
    "molweave/compute/_neutral.py",
    "molweave/compute/_neutral_worker.py",
    "molweave/neutral_cp.py",
    "molweave/neutral_report.py",
    "molweave/pubchem_data.py",
    "molweave/pubchem_http.py",
    "molweave/_molfile_worker.py",
    "molweave/grid.py",
    "molweave/grid_import.py",
    "molweave/grid_files.py",
    "molweave/solid/_grid.py",
    "molweave/solid/_kpoints.py",
    "molweave/solid/_volume.py",
    "molweave/solid/_volume_fit.py",
    "molweave/solid/_volume_report.py",
    "molweave/solid/_volume_plot.py",
    "molweave/volume.py",
    "molweave/volume_report.py",
    "molweave/solid/_grid_setup.py",
    "molweave/solid/_grid_log.py",
    "molweave/solid/_grid_report.py",
    "molweave/solid/_grid_replay.py",
    "molweave/checklist.py",
    "molweave/questions.py",
    "molweave/geometry.py",
    "molweave/geometry_source.py",
    "molweave/geometry_views.py",
    "molweave/visual/selected.py",
    "molweave/question_report.py",
    "molweave/literature/plan_terms.py",
    "molweave/search_returns.py",
    "molweave/chemistry/questions.py",
    "molweave/chemistry/surface.py",
    "molweave/literature/checklist.py",
    "molweave/literature/checklist_export.py",
    "molweave/neighbors.py",
    "molweave/ensemble/_neighbors.py",
    "molweave/ensemble/_neighbor_structure.py",
    "molweave/term_helper.py",
    "molweave/literature/terms.py",
    "molweave/literature/_terms_data.py",
    "molweave/li_comparison.py",
    "molweave/ensemble/_li_comparison.py",
    "molweave/lithium.py",
    "molweave/chemistry/lithium.py",
    "molweave/chemistry/li_cp.py",
    "molweave/compute/_li_pbe0.py",
    "web/assets/frequency.js",
    "web/assets/issn.js",
    "web/assets/library.js",
    "web/assets/openalex.js",
    "web/assets/precision.js",
    "web/assets/relax.js",
    "web/assets/search-pages.js",
    "web/assets/search-source.js",
    "web/assets/switch.js",
    "web/assets/vibrations.js",
    "web/assets/result-ai.js",
    "molweave/literature/doi.py",
    "molweave/literature/doaj.py",
    "molweave/literature/journal.py",
    "molweave/literature/software.py",
    "molweave/attribution.py",
    "molweave/records.py",
    "molweave/consent.py",
    "web/README.md",
    "molweave/rendering.py",
    "molweave/workflow.py",
    "molweave/visual/pymol_render.py",
    "molweave/visual/_pymol_worker.py",
    "molweave/visual/cube.py",
    "molweave/ensemble/requirements.txt",
    *(
        f"molweave/ensemble/_{part}.py"
        for part in ("common", "conformers", "plots", "sample", "trajectory")
    ),
    *(
        f"molweave/literature/{part}.py"
        for part in ("export", "online", "rankings", "review", "search")
    ),
    "molweave/__init__.py",
    "molweave/__main__.py",
    "molweave/server.py",
    "molweave/report.py",
    "requirements.txt",
    "web/index.html",
    "web/assets/app.js",
    "web/assets/style.css",
    CATALOG,
    *(f"molweave/{p}/__init__.py" for p in MODULES),
    *(f"molweave/{p}/README.md" for p in MODULES),
}
START = "Start-MolWeave.cmd"


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def safe(name):
    if not name or re.search(r'[\x00-\x1f<>:"\\|?*]', name):
        raise ValueError(f"无效文件路径 {name!r}")
    for part in name.split("/"):
        if not part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved():
            raise ValueError(f"无效文件路径 {name!r}")


def selected(name):
    p = PurePosixPath(name)
    if any(
        s.startswith(".") or s in {"__pycache__", "node_modules", "projects", "tests"} for s in p.parts
    ):
        return False
    if (
        name.startswith(("molweave/cnjournals/", "molweave/bibliography/"))
        and len(p.parts) > 3
        and p.parts[2] == "data"
        and p.suffix in {".json", ".csv", ".txt", ".tsv", ".md"}
    ):
        return True
    if name.startswith("molweave/"):
        return (
            p.suffix == ".py"
            or p.name in {"README.md", "requirements.txt", "requirements-xtb.txt"}
            or name == CATALOG
            or name in LOCAL_MODULES.values()
            or (name.startswith("molweave/visual/") and p.suffix in {".ttf", ".otf"})
        )
    if name.startswith("web/assets/"):
        return p.suffix in {".js", ".css", ".png", ".svg", ".webp", ".woff2", ".txt", ".md"}
    return name in {
        *ROOT_READMES,
        *GUIDE_IMAGES,
        *PUBLIC_FILES,
        "LICENSE.md",
        "LICENSE.txt",
        "CHANGELOG.md",
        "requirements.txt",
        "web/index.html",
        "web/README.md",
    }


FREQUENCY_FIXTURES = "tests/compute/evidence/xtb-frequencies/"
TIGHT_FIXTURES = "tests/compute/evidence/xtb-tight/"
DISTANCE_FIXTURES = "tests/compute/evidence/xtb-gfn2/distance/"
ALPB_FIXTURES = "tests/compute/evidence/xtb-alpb/"
WATER_FIXTURES = "tests/compute/evidence/water-difference/"
LI_CP_FIXTURES = "tests/compute/evidence/li-cp-pbe0-svp/"
CONFORMER_FIXTURES = "tests/compute/evidence/conformer-pbe0/"
TORSION_FIXTURES = "tests/compute/evidence/xtb-torsion/"
REVIEWED_FIXTURES = (
    TORSION_FIXTURES,
    CONFORMER_FIXTURES,
    LI_CP_FIXTURES,
    FREQUENCY_FIXTURES,
    TIGHT_FIXTURES,
    DISTANCE_FIXTURES,
    ALPB_FIXTURES,
    WATER_FIXTURES,
)


def check_resources(names):
    for name in names:
        p = PurePosixPath(name)
        if name.startswith(REVIEWED_FIXTURES) and not developer_file(name):
            raise ValueError(f"请核实新增回放数据和来源 {name}")
        if (
            name.startswith(
                (
                    "molweave/cnjournals/",
                    "molweave/bibliography/",
                    "molweave/curation/",
                    "molweave/literature/",
                    "molweave/chemistry/",
                    "molweave/compute/",
                    "molweave/ensemble/",
                )
            )
            and not selected(name)
            and "__pycache__" not in p.parts
            and not any(part.startswith(".") for part in p.parts)
        ):
            raise ValueError(f"请核实新增数据资源及其再分发许可 {name}")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=inputs.ROOT)


DEV_FILES = {
    "tests/core/task_finder.test.mjs",
    "tests/literature/method_clues.test.mjs",
    "tests/compute/ir_compare.test.mjs",
    TORSION_FIXTURES + "butane.json",
    TORSION_FIXTURES + "branched.json",
    TORSION_FIXTURES + "heptane.json",
    "contract.md",
    "pyproject.toml",
    "requirements-dev.txt",
    ".github/workflows/ci.yml",
    FREQUENCY_FIXTURES + "geometry.xyz",
    FREQUENCY_FIXTURES + "s1-xtb-frequencies-job.json",
    FREQUENCY_FIXTURES + "s1-xtb-frequencies.out",
    FREQUENCY_FIXTURES + "co2-infrared.out",
    FREQUENCY_FIXTURES + "s1-xtb-relax.out",
    TIGHT_FIXTURES + "s1-xtb-relax-job.json",
    TIGHT_FIXTURES + "s1-xtb-relax.out",
    CONFORMER_FIXTURES + "source.json",
    *(
        f"{CONFORMER_FIXTURES}{i:02d}-{file}"
        for i in (1, 2)
        for file in ("frame.xyz", "input.json", "output.out", "result.json")
    ),
    *(
        f"{LI_CP_FIXTURES}s1-pyscf{suffix}"
        for suffix in ("-job.json", ".out", "-difference.json", "-result.json")
    ),
    *(
        f"{WATER_FIXTURES}{case}/s1-pyscf{suffix}"
        for case in ("hf-sto3g-2", "pbe0-svp-2", "pbe0-svp-3")
        for suffix in ("-job.json", ".out", "-difference.json", "-result.json")
    ),
    *(
        f"{DISTANCE_FIXTURES}s1-xtb-f{frame:02d}{suffix}"
        for frame in (1, 2, 3)
        for suffix in ("-job.json", "-raw.json", ".out")
    ),
    *(
        f"{ALPB_FIXTURES}s1-xtb-{medium}{suffix}"
        for medium in ("gas", "alpb")
        for suffix in ("-job.json", "-raw.json", ".out")
    ),
    "tests/release/glyme.json",
    "tests/visual/spectra.json",
    "tests/ci/package.json",
    "tests/ci/package-lock.json",
}


def developer_file(name):
    """Reviewed development files in the source ZIP only, never in the portable runtime."""
    if name in DEV_FILES:
        return True
    if name.startswith(REVIEWED_FIXTURES):
        return False
    p = PurePosixPath(name)
    if any(
        part.startswith(".") or part in {"__pycache__", "node_modules", "projects"} for part in p.parts
    ):
        return False
    if name.startswith("tests/"):
        return (
            p.suffix == ".py"
            or p.name == "README.md"
            or name.startswith("tests/compute/evidence/")
            and p.suffix in {".json", ".out"}
            or name.startswith("tests/ci/")
            and p.suffix == ".txt"
            or name.startswith("tests/solid/crystal-")
            and p.suffix == ".txt"
        )
    if name.startswith("web/tests/"):
        return p.suffix in {".mjs", ".cjs", ".py", ".md"}
    return name.startswith("packaging/") and p.suffix in {".py", ".json", ".txt", ".md", ".cmd", ".sh"}


def snapshot(preview=False, *, development=None):
    # Read only tracked blobs from ONE commit. Do not copy the user's working directory.
    if preview:
        names = (
            git(
                "ls-files",
                "-z",
                "--cached",
                "--others",
                "--exclude-standard",
                "--",
                "molweave",
                "web",
                *GUIDE_IMAGES,
                *(["packaging", "tests", *sorted(DEV_FILES)] if development is not None else []),
                "requirements.txt",
                *PUBLIC_FILES,
                "CHANGELOG.md",
                *ROOT_READMES,
            )
            .decode()
            .split("\0")
        )
        check_resources(names)
        if development is not None:
            for name in names:
                path = inputs.ROOT / name
                if developer_file(name) and path.is_file() and not path.is_symlink():
                    development[name] = path.read_bytes()
        app = {
            n: (inputs.ROOT / n).read_bytes()
            for n in names
            if n and selected(n) and (inputs.ROOT / n).is_file() and not (inputs.ROOT / n).is_symlink()
        }
        return "PREVIEW", app
    commit = git("rev-parse", "--verify", "HEAD").decode().strip()
    app = {}
    checked = set()
    for item in git("ls-tree", "-r", "-z", commit).decode().split("\0"):
        if not item:
            continue
        fields, name = item.split("\t", 1)
        mode, kind, oid = fields.split()
        check_resources([name])
        is_builder = name.startswith("packaging/") or name in {
            f"tests/ci/xtb-{t}.txt" for t in inputs.TARGETS
        }
        is_dev = development is not None and developer_file(name)
        if not selected(name) and not is_builder and not is_dev:
            continue
        if mode not in {"100644", "100755"} or kind != "blob":
            raise ValueError(f"不接受链接或子仓库 {name}")
        data = git("cat-file", "blob", oid)
        if is_dev:
            development[name] = data
        if is_builder:
            if (inputs.ROOT / name).read_bytes().replace(b"\r\n", b"\n") != data.replace(
                b"\r\n", b"\n"
            ):
                raise ValueError(f"打包工具与 HEAD 不符 {name}")
            checked.add(name)
        elif selected(name):
            app[name] = data
    files = [
        *inputs.HERE.glob("*.py"),
        inputs.HERE / "lock.json",
        *(inputs.HERE / "launch").glob("*"),
        *(inputs.HERE / "notices").glob("*"),
        *inputs.HERE.glob("THIRD_PARTY*.md"),
        *(inputs.ROOT / "tests/ci").glob("xtb-*.txt"),
    ]
    for p in files:
        if (
            p.is_file()
            and not p.name.startswith(".")
            and p.relative_to(inputs.ROOT).as_posix() not in checked
        ):
            raise ValueError(f"尚未提交 {p.name}，请使用 --preview 预演")
    return commit, app


def check_frontend(app):
    """Validate the static assets referenced by the project's local ES modules and CSS."""
    for name, data in app.items():
        if name == "web/index.html":
            refs = re.findall(r"""(?:src|href)\s*=\s*["']([^"']+)""", data.decode(), re.IGNORECASE)
        elif name.endswith(".js") or name in LOCAL_MODULES.values():
            refs = re.findall(
                r"""(?:^\s*import\s+(?:[^;\n]+?\s+from\s+)?|\bimport\(\s*)["']([^"']+)""",
                data.decode(),
                re.MULTILINE,
            )
        elif name.endswith(".css"):
            refs = re.findall(
                r"""(?:url\(\s*|@import\s+)["']?([^"')\s]+)""", data.decode(), re.IGNORECASE
            )
        else:
            continue
        for ref in refs:
            if ref.startswith(("data:", "#")) and name.endswith(".css"):
                continue
            # Exact loopback mounts. Each numerical/text module is self-contained.
            if name in LOCAL_MODULES.values():
                raise ValueError("独立浏览器模块不得引用其他资源")
            if ref in LOCAL_MODULES and LOCAL_MODULES[ref] in app:
                continue
            path = posixpath.normpath(posixpath.join(posixpath.dirname(name[3:]), ref))
            if not path.startswith("/assets/") or "web" + path not in app or ref.startswith("//"):
                raise ValueError(f"前端依赖未本地化或缺失 {name} → {ref}")


def check_catalog(content):
    # Check that evidence has survived packaging. The literature module owns
    # scientific eligibility and date rules. A blank basis can be legitimate.
    entries = json.loads(content)
    if not isinstance(entries, list) or not entries:
        raise ValueError("缺少离线文献证据")
    for paper in entries:
        if (
            not isinstance(paper, dict)
            or not all(paper.get(key) for key in ("doi", "title", "date", "support"))
            or not isinstance(paper["support"], list)
            or not all(
                isinstance(row, dict)
                and "basis" in row
                and row.get("method")
                and row.get("description")
                for row in paper["support"]
            )
        ):
            raise ValueError("离线文献题录或方法证据不完整")


def check_citation(data, version):
    """Accept this project's fixed CFF layout without executing packaged code or parsing YAML."""
    fields = data.decode("utf-8").replace("\r\n", "\n").removesuffix("\n").split("\n")
    message = fields.pop(1) if len(fields) > 1 else ""
    expected = [
        "cff-version: 1.2.0",
        "type: software",
        'title: "MolWeave 机理谱"',
        "authors:",
        '  - name: "MolWeave contributors"',
        f'version: "{version}"',
        f'repository-code: "{PROJECT_URL}"',
        f'url: "{PROJECT_URL}"',
        f'license-url: "{PROJECT_URL}/blob/main/LICENSE"',
    ]
    if (
        fields != expected
        or not re.fullmatch(r'message: "[^"\\\x00-\x1f]*"', message)
        or "下载、使用、修改和分发时保留 MolWeave 的来源与署名" not in message
        or "非商业免费，商用须事先另获书面许可" not in message
        or "Commercial use requires prior written permission." not in message
    ):
        raise ValueError("请核对 CITATION.cff 中的软件版本、来源、作者和许可声明")


def validate_app(app):
    if missing := REQUIRED - app.keys():
        raise ValueError(f"应用尚不完整 {sorted(missing)}")
    if empty := [n for n in REQUIRED if not app[n].strip()]:
        raise ValueError(f"必需文件为空 {sorted(empty)}")
    if not all(
        token.encode() in app[name]
        for name in ("LICENSE", "NOTICE", *ROOT_READMES)
        for token in (LICENSE_ID, PROJECT_URL)
    ):
        raise ValueError("请检查 LICENSE、NOTICE、首页和两份手册的非商业署名许可与来源")
    check_catalog(app[CATALOG])
    inputs.check_requirements(app["requirements.txt"])
    for name, data in app.items():
        safe(name)
        if not selected(name) or re.search(
            rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|/Users/[^/\s]+/", data
        ):
            raise ValueError(f"请复核文件范围或本地信息 {name}")
        if name.endswith(".py"):
            compile(data, name, "exec")
    check_frontend(app)
    versions = re.findall(
        rb'(?m)^__version__[ \t]*=[ \t]*["\x27]([0-9][a-zA-Z0-9.\-]*)["\x27][ \t]*\r?$',
        app["molweave/__init__.py"],
    )
    if len(versions) != 1:
        raise ValueError("请在 molweave/__init__.py 中明确指定唯一版本号")
    version = versions[0].decode()
    check_citation(app["CITATION.cff"], version)
    return version


def native(target, name, data):
    if target == "windows-x64" and name.lower().endswith((".exe", ".pyd", ".dll")):
        offset = int.from_bytes(data[60:64], "little")
        if data[:2] != b"MZ" or data[offset : offset + 6] != b"PE\0\0\x64\x86":
            raise ValueError(f"不是 x64 PE 文件 {name}")
        if b"msvcp140-" in data.lower():
            raise ValueError(f"Windows 组件仍依赖未分发运行库 {name}")
    elif target.startswith("linux") and (
        name.endswith("/bin/python3.11") or re.search(r"\.so(\.|$)", name)
    ):
        machine = 183 if target == "linux-arm64" else 62
        if data[:6] != b"\x7fELF\x02\x01" or int.from_bytes(data[18:20], "little") != machine:
            raise ValueError(f"ELF 架构不符 {name}")
    elif target == "macos-arm64" and name.endswith((".so", ".dylib", "/bin/python3.11")):
        # NumPy ships libgcc as a single-slice Apple universal binary.
        thin = data[:8] == b"\xcf\xfa\xed\xfe\x0c\0\0\x01"
        fat = data[:12] == b"\xca\xfe\xba\xbe\0\0\0\x01\x01\0\0\x0c"
        if not (thin or fat):
            raise ValueError(f"Mach-O 架构不符 {name}")


def runtime_files(target):
    config = inputs.LOCK["targets"][target]
    windows = target == "windows-x64"
    stdlib = "Lib/" if windows else "lib/python3.11/"
    with tarfile.open(inputs.check_input(inputs.LOCK["notices"])) as notices:
        for entry in notices:
            p = PurePosixPath(entry.name)
            if entry.isfile() and len(p.parts) == 2 and p.name.startswith("LICENSE"):
                yield "licenses/" + p.name, notices.extractfile(entry).read(), False
    with tarfile.open(inputs.check_input(config["runtime"])) as archive:
        for entry in archive:
            if not entry.isfile() or not entry.name.startswith("python/"):
                continue
            name = entry.name.removeprefix("python/")
            if windows and wheels.microsoft_runtime(name):
                continue
            if name.startswith((stdlib + "site-packages/", stdlib + "ensurepip/")):
                continue
            # Keep stdlib, native libraries and actual interpreter. No pip, builds or symlinks.
            if not (
                name.startswith((stdlib, "DLLs/", "lib/lib"))
                or name in {"bin/python3.11", "python.exe", "LICENSE.txt"}
                or name.endswith(".dll")
            ):
                continue
            if name.endswith((".pyc", ".pyo", ".a")) or "__pycache__" in name:
                continue
            yield "runtime/" + name, archive.extractfile(entry).read(), name == "bin/python3.11"
    for wheel in config["3.11"]:
        with ZipFile(inputs.check_input(wheel)) as archive:
            for name, data in wheels.components(archive, wheel, windows):
                yield "runtime/" + stdlib + "site-packages/" + name, data, False


def launchers(target):
    notices = ["RingDecomposerLib", "boost", "chemdraw", "coordgenlibs", "inchi", "maeparser"]
    for path in [
        inputs.HERE / "THIRD_PARTY.md",
        *(inputs.HERE / "notices" / f"LICENSE.{name}.txt" for name in notices),
    ]:
        if not path.is_file() or path.is_symlink() or not path.read_bytes().strip():
            raise ValueError(f"缺少第三方许可说明 {path.name}")
        name = path.name if path.suffix == ".md" else "licenses/" + path.name
        yield name, path.read_bytes().replace(b"\r\n", b"\n"), False
    files = ["START-HERE.txt", "start.py"]
    if target in {"source", "windows-x64"}:
        files.append(START)
    if target != "windows-x64":
        files.append("start.sh")
    if target in {"source", "macos-arm64"}:
        files.append("Start-MolWeave.command")
    if target == "source":
        files.extend(["install-online.sh", "Install-Online.cmd", "install.py"])
        yield "lock.json", (inputs.HERE / "lock.json").read_bytes().replace(b"\r\n", b"\n"), False
    else:
        files.extend(["xtb_setup.py", "Setup-xTB.cmd" if target == "windows-x64" else "setup-xtb.sh"])
        if target == "macos-arm64":
            files.append("Setup-xTB.command")
        lock = inputs.ROOT / "tests/ci" / f"xtb-{target}.txt"
        if lock.is_symlink() or not lock.is_file():
            raise ValueError(f"缺少 xTB 依赖清单 {target}")
        yield "XTB-LOCK.txt", lock.read_bytes().replace(b"\r\n", b"\n"), False
    for name in files:
        src = {"Start-MolWeave.command": "start.sh", "Setup-xTB.command": "setup-xtb.sh"}.get(
            name, name
        )
        data = (inputs.HERE / "launch" / src).read_bytes().replace(b"\r\n", b"\n")
        if name == "START-HERE.txt" and not all(
            term.encode() in data for term in (*PUBLIC_FILES, PROJECT_URL, LICENSE_ID)
        ):
            raise ValueError("启动说明缺少许可、来源或软件引用信息")
        if name.endswith(".cmd"):
            data = data.replace(b"\n", b"\r\n")
        yield name, data, name.endswith((".sh", ".command"))


def write_zip(path, app, target, commit, *, development=None):
    version = validate_app(app)
    metadata = {
        "version": version,
        "license": LICENSE_ID,
        "source": PROJECT_URL,
        "target": target,
        "commit": commit,
        "inputs": {n: inputs.LOCK["files"][n] for n in inputs.needed(target)},
    }
    manifest = {}
    seen = set()
    with ZipFile(path, "x") as archive:

        def add(name, data, executable=False):
            safe(name)
            if name.casefold() in seen:
                raise ValueError(f"文件名冲突 {name}")
            seen.add(name.casefold())
            info = ZipInfo("MolWeave/" + name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
            archive.writestr(info, data, ZIP_DEFLATED, compresslevel=5)
            manifest[name] = sha256(data).hexdigest()

        for name in sorted(app):
            add(name, app[name])
        if target == "source":
            for name, data in sorted((development or {}).items()):
                if not developer_file(name):
                    raise ValueError(f"未核准的源码文件 {name}")
                add(name, data, name.endswith(".sh"))
        for item in launchers(target):
            add(*item)
        if target != "source":
            for item in runtime_files(target):
                add(*item)
        add("BUILD.json", encoded(metadata))
        add("MANIFEST.json", encoded(manifest))


def blocked_runtime(name):
    if wheels.microsoft_runtime(name):
        return True
    if "/site-packages/" in name:
        item = name.split("/site-packages/", 1)[1]
        if item.startswith(("rdkit/", "rdkit.libs/", "rdkit-stubs/")):
            return not wheels.rdkit_file(item)
    lower = name.lower()
    filename = PurePosixPath(lower).name
    return (
        filename.startswith(
            (".env", "credentials.", "cp2k.", "g09.", "g16.", "vmd.", "pymol.", "xtb.", "tblite.")
        )
        or filename.endswith((".key", ".pem", ".pfx", ".p12", ".log"))
        or filename in {"cp2k", "vmd", "pymol", "g09", "g16", "project.json", "xtb", "tblite"}
        or "/site-packages/tblite/" in lower
        or "/site-packages/pymol/" in lower
    )


def guide_anchors(text):
    """Our guides use ATX headings and named anchors for old README bookmarks."""
    # Omit fenced examples (including shell comments) and strip inline link targets.
    body = re.sub(r"^```[^\n]*\n.*?^```[ \t]*$", "", text, flags=re.MULTILINE | re.DOTALL)
    anchors = set(re.findall(r'<a (?:name|id)="([^"]+)">', body))
    for title in re.findall(r"^#{1,6}[ \t]+(.+)$", body, flags=re.MULTILINE):
        label = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", title)
        slug = re.sub(r"[^\w -]", "", label.strip().lower()).replace(" ", "-")
        anchors.add(slug)
    return anchors


def check_readme_links(archive, manifest):
    """Resolve guide links against this ZIP only, including offline chapter links."""
    guides = {
        name: archive.read("MolWeave/" + name).decode("utf-8")
        for name in manifest
        if posixpath.basename(name) in ROOT_READMES and not name.startswith("runtime/")
    }
    anchors = {name: guide_anchors(text) for name, text in guides.items()}
    for name, text in guides.items():
        for link in re.findall(r"\]\(([^)\s]+)\)", text):
            address = urlsplit(link)
            if address.scheme or address.netloc:
                continue
            relative = unquote(address.path)
            dest = (
                posixpath.normpath(posixpath.join(posixpath.dirname(name), relative))
                if relative
                else name
            )
            if dest not in manifest:
                raise ValueError(f"包内 README 链接没有对应文件 {name} → {link}")
            if dest in anchors and address.fragment and unquote(address.fragment) not in anchors[dest]:
                raise ValueError(f"包内 README 链接没有对应章节 {name} → {link}")


def verify(path):
    manifest = {}
    with ZipFile(path) as archive:
        meta = json.loads(archive.read("MolWeave/BUILD.json"))
        target = meta["target"]
        if meta.get("license") != LICENSE_ID or meta.get("source") != PROJECT_URL:
            raise ValueError("包内来源或许可信息不符")
        if target not in TARGETS or meta["inputs"] != {
            n: inputs.LOCK["files"][n] for n in inputs.needed(target)
        }:
            raise ValueError("目标或依赖清单不匹配")
        names = set()
        allowed = {"BUILD.json", "MANIFEST.json"} | {name for name, _, _ in launchers(target)}
        app = {}
        for info in archive.infolist():
            name = info.filename.removeprefix("MolWeave/")
            safe(name)
            if (
                name == info.filename
                or name.casefold() in names
                or not stat.S_ISREG(info.external_attr >> 16)
            ):
                raise ValueError(f"非预期文件或链接 {info.filename}")
            names.add(name.casefold())
            if name == "MANIFEST.json":
                continue
            data = archive.read(info)
            if selected(name):
                app[name] = data
            elif target == "source" and developer_file(name):
                pass
            elif name.startswith("runtime/"):
                if blocked_runtime(name):
                    raise ValueError(f"运行时包含不应分发的文件 {name}")
                native(target, name, data)
            elif name not in allowed and not (
                target != "source" and name.startswith("licenses/LICENSE")
            ):
                raise ValueError(f"意外文件 {name}")
            manifest[name] = sha256(data).hexdigest()
        if manifest != json.loads(archive.read("MolWeave/MANIFEST.json")):
            raise ValueError("文件清单或 SHA-256 不匹配")
        check_readme_links(archive, manifest)
        if validate_app(app) != meta["version"]:
            raise ValueError("版本不匹配")
        for name, data, executable in launchers(target):
            info = archive.getinfo("MolWeave/" + name)
            if archive.read(info) != data or bool(info.external_attr >> 16 & 0o111) != executable:
                raise ValueError(f"启动器无效 {name}")
        if target != "source":
            win = target == "windows-x64"
            binary = "runtime/python.exe" if win else "runtime/bin/python3.11"
            if not win and not archive.getinfo("MolWeave/" + binary).external_attr >> 16 & 0o111:
                raise ValueError("Python 缺少可执行权限")
            for name in (
                binary,
                "licenses/LICENSE.cpython.txt",
                "runtime/LICENSE.txt" if win else "runtime/lib/python3.11/LICENSE.txt",
            ):
                if name not in manifest:
                    raise ValueError(f"缺少运行时文件 {name}")
            for wheel in inputs.LOCK["targets"][target]["3.11"]:
                dist = "-".join(wheel.split("-")[:2]) + ".dist-info/"
                if not any("/site-packages/" + dist + "licenses/" in name for name in manifest):
                    raise ValueError(f"缺少依赖授权 {wheel}")
            for entry in wheels.RDKIT_FILES:
                if not any(name.endswith("/site-packages/" + entry) for name in manifest):
                    raise ValueError(f"缺少 RDKit 文件 {entry}")
        elif any(name.startswith("runtime/") for name in manifest):
            raise ValueError("源码包混入了运行时")
    return meta


def build(targets, preview=False):
    development = {} if "source" in targets else None
    commit, app = snapshot(preview, development=development)
    version = validate_app(app)
    out = inputs.WORK / "preview" if preview else OUTPUT
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as temp:
        for target in targets:
            path = Path(temp) / f"MolWeave-{version}-{commit[:12]}-{target}.zip"
            write_zip(path, app, target, commit, development=development)
            verify(path)
            digest = inputs.digest(path)
            sidecar = path.with_suffix(".zip.sha256")
            sidecar.write_bytes(f"{digest}  {path.name}\n".encode("ascii"))
            path.replace(out / path.name)
            sidecar.replace(out / sidecar.name)
            print(out / path.name, digest, flush=True)


def check_digest(path):
    digest = inputs.digest(path)
    if path.with_suffix(".zip.sha256").read_text("ascii").strip() != f"{digest}  {path.name}":
        raise ValueError(f"ZIP 校验不符 {path}")
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="action", required=True)
    for action in ("fetch", "build"):
        cmd = cmds.add_parser(action)
        cmd.add_argument("--target", action="append", choices=TARGETS)
        if action == "build":
            cmd.add_argument(
                "--preview", action="store_true", help="仅预演，使用工作树并输出到 .local/pack/preview"
            )
    check = cmds.add_parser("verify")
    check.add_argument("files", type=Path, nargs="+")
    args = parser.parse_args()
    if args.action == "verify":
        for path in args.files:
            check_digest(path)
            meta = verify(path)
            print("OK", path, meta["commit"])
    elif args.action == "fetch":
        inputs.fetch(args.target or TARGETS)
    else:
        build(args.target or TARGETS, args.preview)


if __name__ == "__main__":
    main()
