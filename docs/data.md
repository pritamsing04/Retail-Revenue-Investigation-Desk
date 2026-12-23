# Data acquisition

Use the original two-sheet Excel workbook from the [UCI Online Retail II dataset page](https://archive.ics.uci.edu/dataset/502/online%2Bretail%2Bii). Select **Download**, extract `online_retail_II.xlsx`, and place it at `data/raw/online_retail_II.xlsx` or pass its location to `--workbook`. The archive can also be retrieved directly:

```sh
mkdir -p data/raw
curl --fail --location \
  'https://archive.ics.uci.edu/static/public/502/online%2Bretail%2Bii.zip' \
  --output data/raw/online-retail-ii.zip
unzip -n data/raw/online-retail-ii.zip -d data/raw
```

Daqing Chen (2012), *Online Retail II*, UCI Machine Learning Repository, DOI [10.24432/C5CG6D](https://doi.org/10.24432/C5CG6D). Licensed under [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/).

The input fingerprint is written to `source_profile.json`. Keep the original workbook and retain that fingerprint with any output used for analysis. The pytest suite creates small workbooks locally and can run without the UCI download.
