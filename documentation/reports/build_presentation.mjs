import fs from "node:fs/promises";
import path from "node:path";
import { Presentation, PresentationFile } from "@oai/artifact-tool";

const OUT = path.resolve(".codex-build/AgriAir_Project_Presentation_candidate.pptx");
const QA = path.resolve(".codex-build/rendered_slides");
const SCREENSHOT = path.resolve("documentation/reports/assets/archived_replay_dashboard.png");
const W = 1280, H = 720;
const C = { bg: "#F7F6F0", white: "#FFFFFF", dark: "#18372A", green: "#347858", sage: "#A9B99A", pale: "#E9EEE5", gray: "#68766D", ink: "#202C25", orange: "#B9783D", line: "#D9E0D7" };

const deck = Presentation.create({ slideSize: { width: W, height: H } });

function addText(slide, text, x, y, w, h, size = 20, color = C.ink, bold = false, alignment = "left") {
  const shape = slide.shapes.add({
    geometry: "textbox",
    position: { left: x, top: y, width: w, height: h },
    fill: "none",
    line: { style: "solid", fill: "none", width: 0 },
    text: { text, style: { fontSize: `${size}pt`, color, bold, typeface: "Arial", alignment } },
  });
  shape.text.insets = 0;
  return shape;
}

function addRect(slide, x, y, w, h, fill, line = "none") {
  return slide.shapes.add({ geometry: "rect", position: { left: x, top: y, width: w, height: h }, fill, line: { style: "solid", fill: line, width: line === "none" ? 0 : 1 } });
}

function base(title, kicker = "AGRIAIR RESEARCH PROTOTYPE") {
  const slide = deck.slides.add();
  slide.background.fill = C.bg;
  addText(slide, kicker, 72, 38, 820, 22, 10, C.green, true);
  addText(slide, title, 72, 74, 1135, 62, 30, C.dark, true);
  addRect(slide, 72, 151, 1136, 2, C.line);
  addText(slide, "AgriAir  |  Bihar air-quality research", 72, 678, 900, 18, 9, C.gray, false);
  addText(slide, String(deck.slides.items.length).padStart(2, "0"), 1160, 678, 45, 18, 9, C.gray, false, "right");
  return slide;
}

function notes(slide, text) { slide.speakerNotes.text = text; }

// 1. Cover
{
  const slide = deck.slides.add();
  slide.background.fill = C.bg;
  addRect(slide, 0, 0, 22, H, C.green);
  addText(slide, "AGRIAIR  /  FINAL YEAR PROJECT", 88, 86, 900, 26, 12, C.green, true);
  addText(slide, "Deep learning based\nair quality forecasting", 88, 160, 900, 150, 38, C.dark, true);
  addText(slide, "Agricultural study areas in Bihar", 91, 338, 900, 43, 22, C.gray);
  addRect(slide, 90, 415, 130, 5, C.sage);
  addText(slide, "24-hour PM2.5 and PM10 research prototype", 90, 448, 910, 36, 18, C.ink);
  addText(slide, "[Student name]  ·  [Department / Institution]  ·  [Mentor]", 90, 618, 1050, 24, 12, C.gray);
  notes(slide, "Replace the student, institution, and mentor placeholders before submission. Project scope and evidence are summarized in the AgriAir technical report.");
}

// 2. Problem and goal
{
  const slide = base("The project connects station data to a local forecast demo");
  addText(slide, "PROBLEM", 78, 192, 180, 24, 11, C.green, true);
  addText(slide, "Monitoring stations are sparse. Their readings are valuable environmental references, but they are not direct measurements from individual farms.", 78, 231, 470, 144, 22, C.ink);
  addRect(slide, 622, 192, 2, 364, C.line);
  addText(slide, "PROJECT GOAL", 678, 192, 210, 24, 11, C.green, true);
  addText(slide, "Use the previous 72 hours of PM history and archived weather forecasts to estimate PM2.5 and PM10 for the next 24 hours at supported Bihar monitoring stations.", 678, 231, 475, 170, 22, C.ink);
  addText(slide, "The dashboard labels measured candidates and model outputs separately.", 678, 449, 470, 64, 17, C.gray);
  notes(slide, "The system does not extrapolate point-monitor readings to farms or claim crop-yield effects. Those require separately validated geographic and agronomic models.");
}

// 3. Data base
{
  const slide = base("The data audit sets the limits of the model");
  const metrics = [
    { x: 84, n: "46", label: "location candidates", note: "44 coordinates inside Bihar" },
    { x: 370, n: "297,217", label: "PM/weather candidates", note: "source provenance retained" },
    { x: 665, n: "2,369", label: "complete 00Z windows", note: "72-hour history → 24 targets" },
    { x: 960, n: "985 / 985", label: "archived weather runs", note: "daily 00Z audit" },
  ];
  for (const m of metrics) {
    addText(slide, m.n, m.x, 230, 250, 70, 30, C.green, true);
    addRect(slide, m.x, 316, 235, 3, C.sage);
    addText(slide, m.label, m.x, 341, 248, 44, 17, C.dark, true);
    addText(slide, m.note, m.x, 397, 248, 60, 14, C.gray);
  }
  addText(slide, "Strict 100% OpenAQ coverage across all 96 PM hours leaves no OpenAQ windows. XKDR coverage is unknown and is kept separate.", 84, 520, 1080, 64, 16, C.ink);
  notes(slide, "Counts from the repository's audited inventory, multi-year candidate dataset, 00Z forecast windows, and archived IFS audit. These are feasibility counts, not a statement of continuous monitoring or data certification.");
}

// 4. Architecture diagram
{
  const slide = base("The AgriAir pipeline");
  const nodes = [
    { x: 78, title: "Public data", body: "OpenAQ / CPCB\nweather archives" },
    { x: 272, title: "Audit + align", body: "provenance\ncoverage / UTC" },
    { x: 466, title: "Forecast windows", body: "72h PM + 24h\narchived weather" },
    { x: 660, title: "PyTorch models", body: "LSTM / GRU /\nCNN-LSTM + baselines" },
    { x: 854, title: "FastAPI + PostGIS", body: "metadata +\nresearch endpoints" },
    { x: 1048, title: "React dashboard", body: "map + history +\narchived replay" },
  ];
  for (const [i, n] of nodes.entries()) {
    addRect(slide, n.x, 266, 158, 158, i === 3 ? C.pale : C.white, C.line);
    addText(slide, n.title, n.x + 12, 289, 134, 50, 15, C.dark, true, "center");
    addText(slide, n.body, n.x + 10, 350, 138, 52, 12, C.gray, false, "center");
    if (i < nodes.length - 1) {
      addRect(slide, n.x + 162, 340, 28, 3, C.sage);
      addText(slide, "›", n.x + 168, 318, 30, 42, 24, C.green, true, "center");
    }
  }
  addText(slide, "The standard forecasts endpoint stays disabled. A separate endpoint demonstrates archived inference only.", 82, 491, 1080, 54, 17, C.ink);
  notes(slide, "Architecture reflects implemented local modules. Authentication, scheduled ingestion, forecast persistence, and cloud deployment remain future work.");
}

// 5. Model method
{
  const slide = base("The model predicts 24 hours using only issue-time inputs");
  addText(slide, "PAST OBSERVATIONS", 82, 222, 230, 23, 11, C.green, true);
  addText(slide, "72 hourly PM values", 82, 260, 270, 47, 20, C.dark, true);
  addText(slide, "train-only normalization\nstation + pollutant identity", 82, 317, 290, 70, 15, C.gray);
  addRect(slide, 363, 303, 70, 3, C.sage); addText(slide, "›", 397, 279, 30, 45, 24, C.green, true, "center");
  addRect(slide, 445, 233, 245, 172, C.pale, C.sage);
  addText(slide, "GRU", 463, 267, 210, 34, 19, C.dark, true, "center");
  addText(slide, "encoder–decoder", 463, 303, 210, 30, 15, C.dark, false, "center");
  addText(slide, "24-step PM output", 463, 339, 210, 35, 15, C.green, true, "center");
  addRect(slide, 718, 303, 70, 3, C.sage); addText(slide, "›", 750, 279, 30, 45, 24, C.green, true, "center");
  addText(slide, "ARCHIVED FUTURE WEATHER", 811, 222, 340, 23, 11, C.green, true);
  addText(slide, "Temperature · humidity\nwind · precipitation", 811, 260, 340, 73, 18, C.dark, true);
  addText(slide, "Wind direction uses sine/cosine. Precipitation uses an interval-overlap approximation.", 811, 347, 350, 74, 14, C.gray);
  addRect(slide, 82, 485, 1060, 2, C.line);
  addText(slide, "2024 train  →  2025 validation  →  2026 development holdout", 82, 515, 1060, 35, 18, C.ink, true);
  addText(slide, "The reused 2026 period is not an independent confirmatory test.", 82, 562, 1060, 32, 15, C.orange, true);
  notes(slide, "Input/target dimensions, features, and split years are taken from train_sequence_models.py and model_evaluation_protocol.md. The recurrent models use 2024-only scaler fitting and 2025 validation-loss checkpoint selection.");
}

// 6. Results chart
{
  const slide = base("GRU beats persistence, not seasonal naive");
  addText(slide, "2026 development holdout · macro across six station–pollutant streams · µg/m³", 82, 177, 1080, 28, 13, C.gray);
  slide.charts.add("bar", {
    position: { left: 74, top: 220, width: 810, height: 380 },
    categories: ["Previous-day seasonal naive", "GRU (3-seed mean)", "LSTM (3-seed mean)", "CNN-LSTM (3-seed mean)", "Persistence"],
    series: [{ name: "Macro MAE", values: [16.895, 17.481, 18.236, 18.672, 18.746], fill: C.green }],
    hasLegend: false,
    barOptions: { direction: "bar", grouping: "clustered", gapWidth: 72 },
    chartFill: "none", chartLine: { style: "solid", fill: "none", width: 0 },
    plotAreaFill: "none", plotAreaLine: { style: "solid", fill: "none", width: 0 },
    xAxis: { majorGridlines: { style: "solid", fill: C.line, width: 1 }, min: 0, max: 22 },
    yAxis: { min: 0, max: 22, majorGridlines: { style: "solid", fill: "none", width: 0 } },
  });
  addText(slide, "GRU RMSE", 927, 259, 230, 25, 12, C.gray, true);
  addText(slide, "24.576 ± 0.485", 927, 292, 280, 46, 20, C.dark, true);
  addText(slide, "Random Forest MAE", 927, 376, 260, 25, 12, C.gray, true);
  addText(slide, "14.846", 927, 409, 260, 46, 20, C.dark, true);
  addText(slide, "Fixed RF is a comparator, not the deep-learning model selection.", 927, 470, 255, 74, 14, C.gray);
  addText(slide, "No model is approved for deployment. Errors are development evidence only.", 82, 620, 1090, 25, 14, C.orange, true);
  notes(slide, "Source: datasets/intermediate/sequence_model_seed_stability_00Z.md and random_forest_evaluation_00Z.md. GRU three-seed population SD is seed variability, not a confidence interval. The repeatedly inspected 2026 holdout has source and weather-model regime changes.");
}

// 7. Dashboard image
{
  const slide = base("The dashboard labels the forecast as an archived replay");
  slide.images.add({ blob: new Uint8Array(await fs.readFile(SCREENSHOT)), contentType: "image/png", alt: "AgriAir dashboard displaying a Patna PM2.5 archived GRU replay", fit: "contain", position: { left: 72, top: 176, width: 1136, height: 426 } });
  addText(slide, "Issue time varies by station and pollutant. Forecast values are estimates, not observations.", 82, 620, 1090, 26, 14, C.gray);
  notes(slide, "Dashboard capture supplied during this project thread. The Patna PM2.5 screenshot shows the issue time available for that selected stream; it is a historical replay and not a live forecast.");
}

// 8. Evidence boundary
{
  const slide = base("Working research prototype, not operational service");
  addText(slide, "IMPLEMENTED AND TESTED", 82, 198, 470, 26, 11, C.green, true);
  addText(slide, "• Station inventory and Bihar boundary map\n• Source-separated historical candidate explorer\n• 72h → 24h forecast-window builder\n• Persistence, RF, LSTM, GRU, CNN-LSTM comparisons\n• Archived GRU API replay for six supported streams", 82, 242, 506, 260, 18, C.dark);
  addRect(slide, 632, 194, 2, 380, C.line);
  addText(slide, "NOT YET VALIDATED OR DEPLOYED", 688, 198, 500, 26, 11, C.orange, true);
  addText(slide, "• Independent prospective test period\n• Live scheduled data and forecast ingestion\n• Confirmatory model selection\n• Farm-level spatial estimates or crop-risk categories\n• AQI, SHAP explanations, calibrated intervals\n• Authentication and cloud deployment", 688, 242, 500, 280, 18, C.ink);
  notes(slide, "All items are consistent with the report and current repository. Do not describe an archived replay as a live forecast. Do not claim farm-level values, crop impacts, AQI, or uncertainty outputs.");
}

// 9. Timeline
{
  const slide = base("The two-day finish focuses on a reliable demonstration");
  addText(slide, "NOW", 82, 210, 180, 25, 11, C.green, true);
  addText(slide, "Run the API and dashboard on the presentation computer. Check the six station/pollutant combinations. Capture the working pages.", 82, 250, 440, 140, 20, C.dark);
  addRect(slide, 604, 205, 2, 344, C.line);
  addText(slide, "BEFORE SUBMISSION", 680, 210, 260, 25, 11, C.green, true);
  addText(slide, "Fill student, mentor, and institution details. Rehearse the 3-minute walkthrough. Keep the data and validation caveats visible.", 680, 250, 460, 140, 20, C.dark);
  addText(slide, "AFTER SUBMISSION", 82, 454, 220, 25, 11, C.orange, true);
  addText(slide, "Freeze the evaluation protocol, collect an untouched period, then run confirmatory metrics before promoting a model.", 82, 495, 1050, 65, 18, C.ink);
  notes(slide, "The two-day priorities are optimized for the academic demonstration. They do not remove the scientific need for a prospective untouched test before operational claims.");
}

function referenceSlide(title, lines) {
  const slide = base(title, "SELECTED VERIFIED LITERATURE");
  const left = lines.slice(0, 3), right = lines.slice(3);
  const col = (items, x) => {
    let y = 215;
    for (const item of items) {
      addText(slide, item, x, y, 510, 105, 14, C.ink);
      y += 133;
    }
  };
  col(left, 82); col(right, 670);
  notes(slide, "References are listed with DOI links and were checked against publisher, PubMed, or journal records. Full references appear in the project report.");
}

// 10–11. Selected references
referenceSlide("Selected literature  |  methods and sequence models", [
  "[1] Zhao et al. (2019). LSTM-FC for PM2.5 prediction. Chemosphere 220, 486–492. doi:10.1016/j.chemosphere.2018.12.128",
  "[2] Qi et al. (2019). GC-LSTM for spatiotemporal PM2.5 forecasting. Science of the Total Environment 664, 1–10. doi:10.1016/j.scitotenv.2019.01.333",
  "[3] Tao et al. (2019). 1D ConvNets and bidirectional GRU for air-pollution forecasting. IEEE Access 7, 76690–76698. doi:10.1109/ACCESS.2019.2921578",
  "[4] Xayasouk et al. (2020). LSTM and deep autoencoder for air-pollution prediction. Sustainability 12(6), 2570. doi:10.3390/su12062570",
  "[5] Bekkar et al. (2021). Deep learning air-pollution prediction in a smart city. Journal of Big Data 8, 161. doi:10.1186/s40537-021-00548-1",
]);
referenceSlide("Selected literature  |  spatial models and reviews", [
  "[6] Chae et al. (2021). Interpolated CNN prediction models for PM10 and PM2.5. Scientific Reports 11, 11952. doi:10.1038/s41598-021-91253-9",
  "[7] Zhang et al. (2023). CNN-LSTM PM2.5 forecasting across Beijing–Tianjin–Hebei. Atmosphere 14(9), 1392. doi:10.3390/atmos14091392",
  "[8] Méndez et al. (2023). Machine-learning algorithms to forecast air quality: a survey. Artificial Intelligence Review 56, 10031–10066. doi:10.1007/s10462-023-10424-4",
  "[9] Zhang et al. (2024). Deep-learning architecture for PM2.5 concentration prediction: a review. PubMed Central: PMC10910069.",
  "[10] Sharma et al. (2025). Deep learning for PM at Kota, India. EQA 66, 107–115. doi:10.6092/issn.2281-4485/20687",
]);

await fs.mkdir(path.dirname(OUT), { recursive: true });
await fs.mkdir(QA, { recursive: true });
for (const [index, slide] of deck.slides.items.entries()) {
  const png = await deck.export({ slide, format: "png", scale: 1 });
  await fs.writeFile(path.join(QA, `slide-${String(index + 1).padStart(2, "0")}.png`), new Uint8Array(await png.arrayBuffer()));
}
const file = await PresentationFile.exportPptx(deck);
await file.save(OUT);
console.log(`Wrote ${OUT} with ${deck.slides.items.length} slides.`);
