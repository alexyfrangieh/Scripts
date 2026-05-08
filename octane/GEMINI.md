# Gemini Assistant Project Guide: Octane
 
 This document provides context for AI assistants working on the Octane project.
 
 ## 1. Project Overview
 
 Octane is a high-performance, browser-based tool for real-time text layout on custom canvases. It's built with a lightweight Go backend and a vanilla JavaScript frontend.
 
 -   **Backend**: Go. Serves the frontend and provides APIs for file saving and zipping.
 -   **Frontend**: Vanilla JavaScript (ES Modules). Focuses on direct DOM manipulation and 2D Canvas rendering for maximum performance. There are no frontend frameworks like React or Vue.
 -   **Configuration**: The backend reads from `octane.env` (if present) to configure ports, save paths, and log levels. `OCTANE_SAVE_PATH` is the primary variable for export locations.
 
 ## 2. Key Files & Architecture
 
 -   `main.go`: The entire Go backend. It's a single-file, standard-library-based web server.
 -   `install.sh`: The deployment script. It builds the Go binary, sets up a `systemd` service, and configures firewall rules.
 -   `octane.env`: Local environment configuration file.
 -   `web/`: The root for all frontend code.
     -   `web/index.html`: The main HTML file.
     -   `web/modules/`: Contains all JavaScript modules.
         -   `state.js`: Manages the global application state object. Changes to this state trigger re-renders.
         -   `rendering.js`: Handles all 2D canvas drawing logic. `scheduleRender()` is the main entry point, which uses `requestAnimationFrame`.
         -   `view.js`: Manages canvas sizing, zoom, and calculating layout metrics.
         -   `fonts.js`: Populates the font list from `web/fonts/fonts.json` and handles dynamic `@font-face` loading.         
         -   `files.js`: Implements client-side file reading.
         -   `listeners.js`: Centralized setup for all UI event listeners.
         -   `export.js`: Handles the export panel UI, settings, and the client-side frame rendering loop.
 
 ## 3. Core Concepts & Patterns
 
 -   **State-Driven Rendering**: The UI is a function of the global `state` object in `state.js`. To change something on the screen, you update a property on the `state` object and then call `scheduleRender()`. The `updateStateAndRender` helper function in `state.js` simplifies this.
 
 -   **Performance is Critical**: The rendering pipeline is heavily optimized.
     -   Rendering is debounced using `requestAnimationFrame`.
     -   Calculations are done to minimize layout thrashing.
     -   Text is rendered to an offscreen canvas (`layer`) before being drawn to the main canvas, especially for effects like quantization.
 
 -   **Monospace Grid System**: The entire layout is based on a grid of "texels" or character cells. The size of this cell (`state.cellW`, `state.cellH`) is determined by the selected font's base dimensions and a user-defined scale factor.

 -   **Project Synchronization**: Project names are synced across apps via `BroadcastChannel('octane-sync')`. The names are sluggified to ensure safe directory creation on the filesystem.
 
 ## 4. How to Help
 
 -   **Code Generation**: When adding new features, follow the existing modular pattern. For a new UI control, add the element to `dom.js`, add a listener in `listeners.js`, add state in `state.js`, and integrate the logic into `rendering.js` or other relevant modules.
 -   **Refactoring**: Suggest improvements for performance, clarity, and maintainability. For example, simplifying rendering logic or improving Go handler efficiency.
 -   **Debugging**: Help trace issues by analyzing the state flow and rendering pipeline. Given a bug description, you should be able to identify the likely modules involved.
 -   **Go Backend**: The backend is simple. Help is most useful for adding new API endpoints, improving security (e.g., path traversal checks), or enhancing robustness (e.g., better error handling).

## 5. Future Architecture: Unified Export Engine

A major upcoming effort is the unification of the export functionality for both the Glyphs and Strobos applications. The goal is to create a single, high-performance, server-side export engine with a consistent UI and naming scheme across both apps. The implementation will be phased to minimize risk and disruption to the stable Strobos export core.

### A. Guiding Principle: Unify and Upgrade

The core idea is to adopt the Strobos server-side worker model for all exports and standardize the user interface and naming conventions, taking the best features from both systems.

### B. Unified Export Panel & Mode Selection

A single, standardized "Export Panel" will be used in both the Glyphs and Strobos apps, featuring a context-aware **Mode Selector**.

-   **UI:** The panel will display three modes: `Scroll`, `Reel`, and `Footage`.
-   **Context-Aware Disabling:**
    -   In the **Glyphs app**, `Footage` will be disabled.
    -   In the **Strobos app**, `Scroll` and `Reel` will be disabled.

### C. Processing: Server-Side Batch Exports for All

All export operations will be handled by the server-side worker pool via the `/api/batch-export` endpoint. The client will send a payload indicating the `mode` (`scroll`, `reel`, or `footage`), and the backend will route the job to the appropriate rendering logic.

### D. Unified Directory & Naming Convention

-   **Directory Structure:** `<Project Name>/<Mode><Number>` (e.g., `MyProject/reel001`, `MyProject/footage001`).
-   **User Confirmation:** Both apps will prompt the user to confirm the suggested directory name before starting an export.
-   **File Naming:** All exported frames will follow the pattern `prefix_XXXXXX.png`.

### E. Project Name: Synchronization Policy

The project name will be seamlessly synchronized between the Glyphs and Strobos applications using a `BroadcastChannel` (`octane-sync`) and persisted in `localStorage`.

## 6. Unified Export Engine Implementation Progress

The implementation of the Unified Export Engine is underway, following the phased strategy outlined above.

### Current Unified Export Behaviour

- `web/modules/export.js` routes jobs through the shared helper (`web/modules/exporter.js`). `/api/start-export` is the primary path, with `/api/batch-export` and a client-side fallback kept for resilience.
- The backend’s `ensureUniqueNumberedSubdir` normalises and bumps the project/mode subdirectory (e.g. `glyphs-test/block003`, `strobos-test/footage007`). The resolved subdir is echoed to the frontend so UI status and Download Zip links track the actual disk path.
- Server-side glyph rendering now honours font manifests/paths and alpha modes (`alphaBG`, `hollowBG`) that mirror the preview toggles. Reels rendering shares the same helper, so transparent/hollow outputs behave identically in block and slot exports.
- The Slot Machine panel includes Chroma and alpha toggles tied directly to `state.aliasMode` / `state.alphaBG` / `state.hollowBG`, keeping preview and export settings in lock-step with the Block panel.
- Font metadata (`fontsManifestPath`, `fontPath`) is persisted in `state`, re-used on reload, and shipped with every export payload so the Go renderer can resolve the correct TTF even when the binary runs outside the repo root.

### Project Name & Cross-App Sync

- Glyphs and Strobos broadcast project-name changes via a `BroadcastChannel` (`octane-sync`). Both apps trim/sluggify the name and scope exports under `glyphs-<slug>` / `strobos-<slug>`.
- Gonia keeps its own namespace (`gonia/<project>/…`) but follows the same save-path environment configuration (`OCTANE_SAVE_PATH`).
