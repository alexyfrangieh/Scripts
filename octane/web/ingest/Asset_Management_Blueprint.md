# Standardized High-Volume Asset Management Blueprint

## 1. Core Principles & Architecture

This system is designed for **scalability, immutability, and efficient distributed processing** by using content addressing and a decoupled architecture.

| Principle | Description | Rationale |
| :--- | :--- | :--- |
| **Content Addressing** | All source files (SRC/) are named by their **SHA256 hash (Image ID)**, guaranteeing uniqueness and allowing for integrity checks. | Prevents file collisions and enables true deduplication. |
| **Decoupling** | The central database stores only the **Image ID** (as Primary Key) and **relative file paths**. | Keeps the DB lean and flexible; avoids breaking references if file paths change at the root. |
| **Partitioning** | Files are distributed chronologically (Year/Date) and spatially (Hash Prefix) for file system performance. | Optimizes directory traversal and facilitates efficient batch transfers to remote processors. |
| **Metadata Integration** | The original, human-readable camera name is preserved within the metadata (JSON), separate from the file name. | Satisfies human workflow needs (e.g., Lightroom sequencing) without compromising system integrity. |

---

## 2. File System Structure (The Repository)

All assets are organized under dedicated, top-level directories.

| Directory Name | Role | Contents |
| :--- | :--- | :--- |
| `SRC/` | **Source of Truth** | Original, high-resolution images (named by hash). |
| `METADATA/` | **Processing Output** | JSON files containing generated metadata and the **original camera filename**. |
| `V_SMALL/` | **Derived Assets** | Optimized, smaller-size versions. |
| `V_THUMB/` | **Derived Assets** | Thumbnail versions. |

### Standard Path Structure

All directories share the same granular distribution to ensure low file counts per folder:
[ASSET_TYPE]/
└── [YEAR]/
└── [MM-DD]/
└── [XX]/
└── [FULL_HASH_NAME].[EXT]

* **[YEAR]**: Four-digit year (e.g., `2025`).
* **[MM-DD]**: Month and day (e.g., `09-25`). This defines the **Processing Volume**.
* **[XX]**: The **Hash Prefix**. The first **2 characters** of the Image ID. This is the crucial file-system distribution layer.
* **[FULL_HASH_NAME]**: The unique Image ID (e.g., `a1b3c4d5e6f7g8h9...`).

---

### 3. Workflow & Processes

#### Process A: Ingestion & Storage (System Entry Point)

This must be performed **outside of editing software** (e.g., Lightroom).

1.  **Read & Hash:** Read the raw input image and immediately compute its **SHA256 hash**. This result is the **Image ID**. (Hashing is done **at import**.)
2.  **Extract Metadata:** Read the EXIF data to extract the camera serial, shutter count, and original file name (e.g., `336526N00106437.jpg`).
3.  **Path Calculation:** Calculate the target path in `SRC/` using the current date and the Image ID's first two characters (the `Hash Prefix`).
4.  **Write Source:** Write the image to the calculated `SRC/` path, using the **Image ID** as the file name.
5.  **Write Metadata:** Create the corresponding JSON file in the mirrored `METADATA/` path. This JSON **must** include the Image ID and the **`original_filename`** as distinct fields.

#### Process B: Distributed Processing

Processing jobs (e.g., resizing, feature extraction) use the time-based partition as the batch unit.

1.  **Volume Selection:** Select the target `[YEAR]/[MM-DD]` folder—this is the **Volume** to process.
2.  **Transfer:** Sync the entire `SRC/[Volume]` directory to the remote processing machine.
3.  **Process and Mirror:** Scripts iterate through the `SRC/[Volume]`, generate derived assets (V\_SMALL, V\_THUMB) and updated metadata, and write them to their **mirrored paths** within the corresponding asset-type folders.
4.  **Commit to DB:** The Image ID and the relative paths (e.g., `2025/09-25/a1/a1b3c4...jpg`) for all assets are committed to the central database.

#### Process C: External Export (Humanization)

This translates the internal system names back into human-readable names for delivery or external catalogs.

1.  **DB Query:** Query the database using the list of **Image IDs** to retrieve the necessary **metadata paths**.
2.  **Metadata Lookup:** Read the JSON file from the `METADATA/` path and extract the **`original_filename`**.
3.  **Copy Source:** Retrieve the source image (or a derived version like V\_SMALL) using its hash-based path.
4.  **Rename on Export:** Copy the file to the target export directory and **rename the copy** using the extracted **`original_filename`**.

---

### 4. Database Schema Essentials

The database acts purely as an index and linking service.

| Field Name | Type | Notes |
| :--- | :--- | :--- |
| **`image_id`** | String (SHA256 hash) | **Primary Key.** The definitive, immutable content identifier. |
| **`src_path`** | String | Relative path (e.g., `2025/09-25/a1/a1b3c4...jpg`). |
| **`metadata_path`** | String | Relative path to the JSON file. |
| **`project_fk`** | Integer (FK) | Foreign Key linking the asset to a project/client/job. |
| **`ingestion_date`** | Datetime | Used for query partitioning and logging. |