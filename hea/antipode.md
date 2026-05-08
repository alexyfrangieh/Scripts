# Solar Hour Time (SHT) — Technical Specification
## A Spatio-Temporal Coordinate System for the 2013 Photo Archive

---

## 1. Purpose

This document describes a coordinate system and two companion scripts required to tag a corpus of approximately 200,000 photographs taken at 5-minute intervals throughout the full calendar year 2013. The goal is to assign each image a **Solar Hour Time (SHT)** value — its signed offset from True Solar Noon on that date — and to be able to compute the **antipode** of any given image: the diametrically opposite moment on the spherical year model where solar conditions are exactly inverted.

---

## 2. Conceptual Model

### 2.1 The Spherical Year

The calendar year 2013 is mapped onto a sphere using the following conventions:

- **Poles (Latitudinal axis):** The two Equinoxes define the poles.
  - North Pole = Spring Equinox (March 20, 2013)
  - South Pole = Autumn Equinox (September 22, 2013)
- **Equator:** The two Solstices lie on the equator, 180° apart.
  - Prime Meridian intersection with Equator = Summer Solstice at True Solar Noon, Greenwich (June 21, 2013)
- **Latitudinal coordinate:** A given date's angular distance from the nearest Equinox pole, expressed as degrees. The full year (365 days) maps to 360° of latitude.
- **Longitudinal coordinate:** A given moment's offset from True Solar Noon, expressed as degrees. The full solar day maps to 360° of longitude, with Noon at 0° and Midnight at ±180°.

This construction makes the **antipode** of any point simply: flip both coordinates by 180°.

### 2.2 Solar Hour Time (SHT)

SHT is the system's time representation. It is equivalent to **Apparent Solar Time**, a well-established astronomical concept (what a sundial reads), expressed in a noon-centered signed format rather than a 0–24h clock.

- **Unit:** Hours, with two decimal places of precision (approximately 36-second resolution).
- **Range:** −12.000 to +12.000
- **Zero point:** True Solar Noon at the image location on that date.
- **Sign convention:** Negative = before noon (morning/dawn), Positive = after noon (afternoon/dusk).
- **Relation to Solar Hour Angle:** SHT in hours × 15 = Solar Hour Angle in degrees. These are equivalent representations used in solar engineering.

SHT is **not** sidereal time (which is referenced to distant stars and drifts ~4 minutes/day against the sun).

---

## 3. Required Inputs Per Image

The following parameters must be available for each image, either from existing EXIF data or from the pre-computed astro dataset already injected into the archive:

| Parameter | Source | Notes |
|---|---|---|
| Date (YYYY-MM-DD) | EXIF | Already present |
| Time in GMT (HH:MM:SS) | EXIF | Already present |
| Observer Latitude | Pre-computed astro data | Already injected |
| Observer Longitude | Pre-computed astro data | Already injected |
| Equation of Time offset for that date | To be computed | See Section 4.1 |

---

## 4. Script 1 — SHT Generator

### 4.1 Purpose

For each image, convert its GMT timestamp into a signed Solar Hour Time value relative to True Solar Noon at the image's geographic location.

### 4.2 Logical Steps

**Step 1 — Longitude correction**
Convert GMT to Local Mean Solar Time (LMST) by applying the observer's longitude:
- LMST = GMT + (Observer Longitude in degrees / 15) hours
- East longitudes are positive, West are negative.

**Step 2 — Equation of Time (EoT) correction**
Apply the EoT offset for the specific date. The EoT is a precomputable table or formula giving the difference in minutes between mean solar noon and true solar noon for every day of 2013. This shifts the zero point from mean noon to true noon.
- Apparent Solar Time = LMST + EoT(date) expressed in hours

**Step 3 — Center on Noon**
Subtract 12 hours to shift from a 0–24h representation to a –12 to +12 representation:
- SHT = Apparent Solar Time − 12.0

**Step 4 — Output**
The result is the SHT value for that image. Store with sign preserved. The sign encodes dusk/dawn polarity, which cannot be recovered from image luminosity alone on clear twilight days (see Section 6).

### 4.3 Output Format

Suggested EXIF label: `SHT` with value as a signed decimal string, e.g. `−3.472` or `+5.108`.

---

## 5. Script 2 — Antipode Calculator

### 5.1 Purpose

Given any image's date and SHT value, compute the date and SHT of its diametrically opposite point on the spherical year — the moment where the sun's position is exactly inverted relative to the observer.

### 5.2 Logical Steps

**Step 1 — Convert date to latitudinal coordinate**
Express the input date as a day-of-year value (1–365). Map to degrees:
- Lat° = (Day of Year / 365) × 360

**Step 2 — Convert SHT to longitudinal coordinate**
- Lon° = SHT × 15 (since 1 hour = 15°, range −180° to +180°)

**Step 3 — Compute antipode coordinates**
- Antipode Lat° = (Lat° + 180°) mod 360
- Antipode Lon° = (Lon° + 180°) mod 360 — then re-center to −180/+180 range

**Step 4 — Convert antipode latitude back to date**
- Antipode Day of Year = (Antipode Lat° / 360) × 365
- Round to nearest integer to get a calendar date in 2013.
- Equivalently: add 182 or 183 days (half year) to the input date, modulo 365.

**Step 5 — Convert antipode longitude back to SHT**
- Antipode SHT = Antipode Lon° / 15
- Re-center to −12/+12 range.
- Equivalently: add or subtract 12 hours from the input SHT, wrap within −12/+12.

**Step 6 — Convert antipode SHT back to GMT**
Reverse of Script 1:
- Apparent Solar Time = Antipode SHT + 12.0
- LMST = Apparent Solar Time − EoT(Antipode Date)
- GMT = LMST − (Observer Longitude / 15)

### 5.3 Output

The antipode calculator returns:
- Antipode date (YYYY-MM-DD)
- Antipode SHT (signed decimal)
- Antipode GMT time (HH:MM:SS)

---

## 6. Important Implementation Notes

### 6.1 Sign preservation is critical
The SHT sign is the only reliable dusk/dawn discriminator. Empirical observation from the archive confirms that on clear days, two images symmetric around True Noon (e.g. SHT −2.5 and +2.5) produce indistinguishable combined luminosity readings in the six twilight bands (civil, nautical, and astronomical, × 2). The sign must never be dropped, rounded away, or stored as absolute value.

### 6.2 Equation of Time table
For 2013, the EoT should be precomputed for all 365 days and stored as a lookup table (date → minutes offset). This avoids repeated formula evaluation and ensures consistency between Script 1 and Script 2 (which must use the EoT of the *antipode* date, not the input date, in Step 6).

### 6.3 The 365 vs 365.25 question
For 2013 specifically, use 365 days. The .25 correction matters only if the system is generalized to other years or to multi-year archives.

### 6.4 Keplerian speed correction (deferred)
Earth moves faster near perihelion (early January) than aphelion (early July), meaning equal days do not correspond to equal degrees of true orbital angle. A future refinement can apply a non-linear warp to the latitudinal axis to correct for this. This does not affect the current implementation's validity — it is a known approximation.

### 6.5 Observer location dependence
The SHT and its antipode are observer-dependent: they are computed for the specific location where each photograph was taken. Since observer coordinates are already injected into the archive's astro dataset, this is not a limitation in practice.

---

## 7. Glossary

| Term | Definition |
|---|---|
| **SHT (Solar Hour Time)** | Signed hours offset from True Solar Noon. Range −12 to +12. |
| **True Solar Noon** | The moment when the sun crosses the observer's local meridian. Determined by longitude + Equation of Time. |
| **Equation of Time (EoT)** | The difference in minutes between mean noon (clock noon) and true solar noon, varying throughout the year due to orbital eccentricity and axial tilt. |
| **Apparent Solar Time** | Solar time as read by a sundial. SHT is Apparent Solar Time re-centered on noon. |
| **Solar Hour Angle** | SHT expressed in degrees (SHT × 15°). Standard term in solar engineering. |
| **Antipode** | The diametrically opposite point on the spherical year: half a year away in date, half a day away in SHT. |
| **Latitudinal coordinate** | Day-of-year mapped to 0–360°, with equinoxes at the poles. |
| **Longitudinal coordinate** | SHT mapped to ±180°, with True Noon at 0°. |

---

*Specification version 1.0 — prepared for handoff to implementation.*
