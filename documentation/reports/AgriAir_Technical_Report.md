# AgriAir Technical Project Report

## Deep Learning Based Air Quality Forecasting for Agricultural Study Areas in Bihar

**Prepared:** 27 November 2026  
**Student:** [Add student name and registration number]  
**Supervisor:** [Add mentor or supervisor name]  
**Department and institution:** [Add department and institution]

## Abstract

AgriAir is a research prototype for exploring 24-hour PM2.5 and PM10 forecasting near selected monitoring stations in Bihar. It combines a source-audited air-quality archive, meteorological data, archived weather forecasts, a PyTorch sequence-model experiment, a FastAPI service, PostgreSQL/PostGIS persistence, and a React/TypeScript dashboard. The project first assessed station coverage and source quality, then materialized 2,369 source-consistent 00Z forecast windows with 72 hours of PM history and 24 hourly targets. A pooled LSTM, GRU, and CNN-LSTM comparison used chronological 2024/2025/2026 splits, while a fixed Random Forest and naive baselines provided context. Across three seeds, GRU achieved a development-holdout macro MAE of 17.481 ± 0.477 µg/m³ and RMSE of 24.576 ± 0.485 µg/m³; previous-day seasonal naive had lower macro MAE (16.895 µg/m³). The 2026 period has been repeatedly inspected and crosses both an observation-source transition and a weather-model change, so these figures are exploratory, not confirmatory. The dashboard demonstrates a separately labeled archived GRU replay. It does not provide a current operational forecast, farm-level measurement, AQI, crop-risk rating, or validated deployment service.

**Keywords:** air quality, PM2.5, PM10, time-series forecasting, GRU, LSTM, Bihar, weather covariates, geospatial dashboard

## 1. Introduction

Air-quality observations can support environmental monitoring, but fixed stations are sparse and do not directly measure conditions at every farm. AgriAir investigates whether recent PM history and archived weather forecasts can support a short-horizon reference forecast for selected Bihar monitoring stations. The system is designed to make data provenance and the distinction between observation and prediction visible.

The project is not a crop-yield model. It does not infer pollutant concentrations at individual farms from nearby stations, and it does not assign crop damage or AQI categories. Agricultural relevance is framed as a future research context that requires defensible zone definitions, crop calendars, agronomic evidence, and separate validation.

## 2. Problem Statement and Objectives

The main engineering problem is to build a traceable path from uneven, source-specific PM observations and archived meteorological forecasts to a 24-hour model output that can be inspected in a web dashboard. Data coverage and source changes constrain the scientific strength of the results.

Objectives:

- Audit candidate Bihar monitoring locations and their pollutant coverage.
- Preserve source provenance and distinguish raw, intermediate, and modeled data.
- Align hourly PM intervals and archived weather forecast valid times without using future realized weather as a prediction-time feature.
- Compare persistence, seasonal-naive, Random Forest, LSTM, GRU, and CNN-LSTM approaches on chronological windows.
- Provide a working research dashboard for station geography, historical candidate observations, and an explicitly historical forecast replay.
- Document limitations and the data required before any operational or confirmatory claim.

## 3. Related Work

Prior studies motivate sequence models and weather covariates, while also showing that results depend on geography, data length, spatial coverage, and evaluation design. Zhao et al. combined an LSTM temporal component with a spatial combination network and weather forecasts for Beijing station predictions [1]. Qi et al. used graph convolution and LSTM to represent station relationships [2]. Tao et al. combined 1D convolutions with bidirectional GRU [3]. Xayasouk et al. examined LSTM and deep autoencoder models for air-pollution prediction [4]. Bekkar et al. compared recurrent and hybrid deep models with meteorological and neighboring-station information [5]. Chae et al. used interpolation plus CNN to create spatially distributed PM10 and PM2.5 forecasts in South Korea [6]. Zhang et al. evaluated CNN-LSTM for PM2.5 across the Beijing–Tianjin–Hebei region [7]. Surveys by Méndez et al. and Zhang et al. describe the broad model landscape and the need for comparable evaluation protocols [8, 9]. Sharma et al. provide an India-based LSTM/GRU study for PM10 and PM2.5 in Kota, Rajasthan [10]. These results are context only; scores from different datasets and horizons are not directly comparable with AgriAir.

### Selected literature

| Ref. | Study | Method and relevance |
|---|---|---|
| [1] | Zhao et al. (2019), Beijing | LSTM-FC; uses historical air quality, meteorology, weather forecast and day-of-week features for a 48-hour station forecast. |
| [2] | Qi et al. (2019), China | GC-LSTM; models spatial station relationships and temporal PM2.5 variation. |
| [3] | Tao et al. (2019) | 1D ConvNets plus bidirectional GRU for air-pollution forecasting. |
| [4] | Xayasouk et al. (2020) | LSTM and deep autoencoder approaches for air-pollution prediction. |
| [5] | Bekkar et al. (2021), Beijing | Compares LSTM, GRU, CNN and hybrids using pollution, meteorology and neighboring stations. |
| [6] | Chae et al. (2021), South Korea | Interpolated CNN uses spatially gridded pollution and weather inputs for PM10/PM2.5. |
| [7] | Zhang et al. (2023), Beijing–Tianjin–Hebei | CNN-LSTM PM2.5 experiments over multiple cities using pollution and weather/reanalysis features. |
| [8] | Méndez et al. (2023) | Survey of machine-learning air-quality forecasting methods and evaluation choices. |
| [9] | Zhang et al. (2024) | Review of deep-learning architectures and the need for standardized PM2.5 evaluation. |
| [10] | Sharma et al. (2025), Kota, India | CPCB/RSPCB hourly PM10/PM2.5 study comparing LSTM and GRU. |

## 4. Data and Feasibility

### 4.1 Candidate inventory

The live OpenAQ discovery found 46 location candidates in the search region. Sensor metadata lookup succeeded for 45; one remains retryable. Geographic validation placed 44 candidate coordinates inside the Bihar boundary and two outside. The operational model experiment uses three core locations (station IDs 7494, 10599, 10823); other candidate records support data feasibility work but do not enter the pooled sequence model.

### 4.2 Air-quality archive

The multi-year stitched PM/weather candidate contains 297,217 records. It combines source-specific measurements with provenance, coverage fields where reported, and weather overlap metadata. Records from XKDR's CPCB-derived archive and OpenAQ remain distinguished. The dataset is a research candidate table, not a regulator-certified continuous station record. A source-stratified p99.5 review queue flagged 1,497 upper-tail records for inspection without removing them. Raw values were preserved because extreme but finite measurements cannot be ruled invalid solely by a statistical cutoff.

OpenAQ hourly coverage sensitivity demonstrates the effect of completeness rules. There are 282 OpenAQ windows in the all-valid table. Requiring at least 75% coverage for every PM input and target hour leaves 40; requiring 100% leaves zero. A target-only rule retains 66 at 75% and two at 100%. These counts describe feasibility under selected rules, not validity of excluded observations. XKDR coverage is unreported and remains a separate unknown-coverage stratum.

### 4.3 Weather and temporal alignment

An archived ECMWF IFS 00Z forecast audit retrieved 985 of 985 expected daily runs from 14 March 2024 through 23 November 2026. For the 24 forecast target hours, temperature, humidity, wind speed, wind direction, and precipitation are used. Wind direction is encoded as sine and cosine. OpenAQ interval bounds start at UTC `:30`; model features align weather to the PM interval midpoint. Since precipitation is an hourly accumulation, the builder assigns half of the adjacent weather-hour accumulations under a uniform-within-hour approximation. Lead 25 supports the interval calculation for target lead 24.

### 4.4 Sequence windows

The materialized 00Z dataset contains 2,369 source-consistent windows: 2,087 XKDR and 282 OpenAQ. Each window includes 72 PM input values, 24 PM target values, and 120 future-weather values (five variables at 24 target hours). Adjacent daily issue windows overlap in their target hours and are not statistically independent.

## 5. System Architecture

The ingestion and validation scripts preserve API response provenance and generate local candidate tables. Validation code aligns observations and forecast weather, audits source consistency, and builds the sequence windows. PyTorch training scripts fit scalers on training examples, train three recurrent/hybrid models, and write checkpoints plus metrics. A FastAPI backend exposes station metadata, data status, candidate observation history, and a separate archived-replay endpoint. PostgreSQL/PostGIS stores station, boundary, geography-check, model-release, forecast, and candidate-observation structures. The React dashboard presents candidate stations on a Bihar boundary map, source-aware historical observations, and the archived replay chart.

The regular `/api/v1/forecasts` route intentionally returns HTTP 503 because no live, validated inference service is registered. `/api/v1/forecasts/demo` runs an explicitly historical replay from the latest eligible archived window for the requested station/pollutant. The dashboard identifies the model, issue time, source, units, and replay limitation.

## 6. Methodology

### 6.1 Forecast definition

For each supported core station and pollutant, the sequence model receives 72 previous hourly PM values and the archived forecast weather for the next 24 hourly valid times. It predicts 24 PM concentrations. Station and pollutant embeddings condition the pooled model. Model outputs are converted back to µg/m³ and floored at zero.

### 6.2 Model comparison

The sequence experiment compares LSTM encoder-decoder, GRU encoder-decoder, and a CNN-LSTM encoder-decoder. A fixed Random Forest is a traditional machine-learning comparator. Persistence and previous-day seasonal naive are mandatory baselines. All windows use chronological issue-year partitions: 2024 training, 2025 validation, and 2026 development holdout. Neural scalers use 2024 training data only; neural checkpoints select by 2025 validation loss. Three random seeds provide a small stability check. A separate four-fold expanding-window evaluation checks fixed Random Forest performance over 2025 quarters on XKDR-only windows.

### 6.3 Metrics

Primary metrics are MAE and RMSE in µg/m³. Macro scores equally average six station-pollutant streams rather than pooling every target point. The project also records per-stream, per-lead, and bias metrics. No confidence interval is inferred from the three seed runs; their standard deviations describe seed variation only.

## 7. Results

### 7.1 Three-seed neural comparison on the 2026 development holdout

| Model | Macro MAE (µg/m³) | Macro RMSE (µg/m³) | Streams beating best naive MAE |
|---|---:|---:|---:|
| GRU | 17.481 ± 0.477 | 24.576 ± 0.485 | 3 of 6 |
| LSTM | 18.236 ± 0.782 | 26.125 ± 0.942 | 1.33 of 6 on average |
| CNN-LSTM | 18.672 ± 0.835 | 26.536 ± 0.891 | 1.33 of 6 on average |
| Persistence baseline | 18.746 | 27.600 | — |
| Previous-day seasonal naive | 16.895 | 25.458 | — |

The GRU improves on persistence in the stream-macro comparison but does not beat previous-day seasonal naive on macro MAE. It beats the best naive MAE on only three of six streams. The current evidence does not justify selecting a deployable deep model.

### 7.2 Fixed Random Forest diagnostics

The fixed Random Forest achieved a 2026 development-holdout stream-macro MAE/RMSE of 14.846/22.022 µg/m³ and lower MAE than the best naive baseline in five of six streams. Four 2025 expanding folds also show lower fold-macro MAE than the previous-day seasonal naive in each quarter. These periods informed broader model iteration and are development evidence. They do not establish clean generalization or deployment readiness, and the Random Forest result does not replace the project's deep-learning research objective.

### 7.3 Working application demonstration

The API has been exercised for six combinations: stations 7494, 10599, and 10823 with PM10 and PM2.5. Each request returned 24 nonnegative estimates. The latest available issue dates differ by stream: 23 November 2026 for station 7494, 18 November for station 10599, and 22 November for station 10823. This reflects the latest complete archived window and is shown in the interface. The dashboard and API tests pass; the frontend production build completes successfully.

## 8. Limitations and Risks

1. The 2026 holdout has been repeatedly inspected and is not confirmatory. It also crosses the XKDR-to-OpenAQ transition and the ECMWF IFS cycle change on 12 May 2026.
2. Station coverage is incomplete and differs by source; OpenAQ sub-hour coverage is often below strict thresholds, while XKDR coverage is unreported.
3. Monitoring stations are environmental references, not farm measurements. No spatial interpolation to unsensed agricultural zones is implemented.
4. A model replay from an archived weather run is not a current forecast. The API has no operational ingestion schedule, forecast persistence workflow, or live model service.
5. No CPCB AQI calculation, crop-specific exposure threshold, SHAP explanation, calibrated uncertainty interval, user authentication, PDF report endpoint, or cloud deployment is implemented.
6. The uniform-within-hour precipitation allocation and XKDR period-start interpretation are assumptions documented in the feature protocol.

## 9. Conclusion and Immediate Future Work

AgriAir has a reproducible data-audit and modeling workflow plus a usable full-stack research demonstration. It materially advances beyond a notebook: the dashboard links audited geography and source-aware candidate observations to an actual 24-step GRU inference replay. The evaluation evidence remains exploratory. The most urgent next research task is to freeze the model, features, source eligibility, and coverage rules before collecting a genuinely untouched period. In the short academic-demo window, prioritize reproducible setup, screenshots, a clear walkthrough, and honest discussion of the limits. After submission, add CPCB-compliant AQI only after implementing its validity rules; then pursue explainability, uncertainty, farm-zone representation, model persistence, automation, security, and deployment.

## References

[1] J. Zhao, F. Deng, Y. Cai, and J. Chen, “Long short-term memory - Fully connected (LSTM-FC) neural network for PM2.5 concentration prediction,” *Chemosphere*, vol. 220, pp. 486–492, 2019. doi: [10.1016/j.chemosphere.2018.12.128](https://doi.org/10.1016/j.chemosphere.2018.12.128).

[2] Y. Qi, Q. Li, H. Karimian, and D. Liu, “A hybrid model for spatiotemporal forecasting of PM2.5 based on graph convolutional neural network and long short-term memory,” *Science of the Total Environment*, vol. 664, pp. 1–10, 2019. doi: [10.1016/j.scitotenv.2019.01.333](https://doi.org/10.1016/j.scitotenv.2019.01.333).

[3] Q. Tao, F. Liu, Y. Li, and D. Sidorov, “Air pollution forecasting using a deep learning model based on 1D ConvNets and Bidirectional GRU,” *IEEE Access*, vol. 7, pp. 76690–76698, 2019. doi: [10.1109/ACCESS.2019.2921578](https://doi.org/10.1109/ACCESS.2019.2921578).

[4] T. Xayasouk, H. M. Lee, and G. Lee, “Air pollution prediction using long short-term memory (LSTM) and deep autoencoder (DAE) models,” *Sustainability*, vol. 12, no. 6, 2570, 2020. doi: [10.3390/su12062570](https://doi.org/10.3390/su12062570).

[5] A. Bekkar, B. Hssina, S. Douzi, and K. Douzi, “Air-pollution prediction in smart city, deep learning approach,” *Journal of Big Data*, vol. 8, article 161, 2021. doi: [10.1186/s40537-021-00548-1](https://doi.org/10.1186/s40537-021-00548-1).

[6] S. Chae, J. Shin, S. Kwon, S. Lee, S. Kang, and D. Lee, “PM10 and PM2.5 real-time prediction models using an interpolated convolutional neural network,” *Scientific Reports*, vol. 11, article 11952, 2021. doi: [10.1038/s41598-021-91253-9](https://doi.org/10.1038/s41598-021-91253-9).

[7] Z. Zhang, S. Zhang, C. Chen, and J. Yuan, “Application of CNN-LSTM Algorithm for PM2.5 Concentration Forecasting in the Beijing-Tianjin-Hebei Metropolitan Area,” *Atmosphere*, vol. 14, no. 9, 1392, 2023. doi: [10.3390/atmos14091392](https://doi.org/10.3390/atmos14091392).

[8] M. Méndez, M. G. Merayo, and M. Núñez, “Machine learning algorithms to forecast air quality: a survey,” *Artificial Intelligence Review*, vol. 56, pp. 10031–10066, 2023. doi: [10.1007/s10462-023-10424-4](https://doi.org/10.1007/s10462-023-10424-4).

[9] Z. Zhang et al., “Deep-learning architecture for PM2.5 concentration prediction: A review,” 2024. [PubMed Central record](https://pmc.ncbi.nlm.nih.gov/articles/PMC10910069/).

[10] L. Sharma, H. Singh, and M. P. Choudhary, “Application of deep learning techniques for analysis and prediction of particulate matter at Kota city, India,” *EQA - International Journal of Environmental Quality*, vol. 66, pp. 107–115, 2025. doi: [10.6092/issn.2281-4485/20687](https://doi.org/10.6092/issn.2281-4485/20687).

