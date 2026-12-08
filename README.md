# wbes-italy-clean

Clean the World Bank Enterprise Surveys (WBES) Italy 2019–2024 panel dataset.

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/ngocchambui24-cmyk/wbes-italy-clean/blob/main/clean_wbes_italy.ipynb)

**Usage (Colab):** open the notebook → Runtime → Run all → upload `WBES_Italy2024_Data.zip` (or the `.dta`) when prompted. The cleaned outputs are downloaded as a zip at the end.

**Usage (local):** `pip install pyreadstat pandas openpyxl && python clean_wbes_italy.py "Italy _2019_2024_.dta" out`

Outputs: clean CSV (codes), labeled CSV, Stata `.dta` with labels, balanced panel CSV, `nonresponse_codes.csv`, `codebook.xlsx`, `cleaning_log.md`.

Data is not included in this repo.
