# Ingest Pipeline Flow

This flowchart represents the refined, end-to-end ingestion process, including the "Stream-and-Hash" pipe logic.

```mermaid
graph TD
    Entry([sd.py / CLI]) --> |Selection| Phase1
    
    subgraph Phase1 [Phase 1: Intake & Staging - sd_import.py]
        Source[Source Media] --> Preflight{Preflight Decode}
        Preflight -- Corrupt --> ErrLog[Log to 91ERR/corrupt_files.txt]
        ErrLog --> Alert[Write 92MSG/ALERT.txt]
        Preflight -- Healthy --> Pipe[Stream Copy + In-flight Hash]
        Pipe --> SRC[(10SRC: Staged Images)]
        Pipe --> Hash[(30MTA/00hash)]
        Pipe --> EXIF[(30MTA/10exif)]
        
        Pipe -- Failures --> FailLog[Log to 91ERR/failed_imports.txt]
    end

    Phase1 --> Phase2

    subgraph Phase2 [Phase 2: Metadata Enrichment]
        SRC --> Histo[histo.py] --> MTA_H[(30MTA/20histo)]
        SRC --> WX[weather.py] --> MTA_W[(30MTA/30weather)]
        SRC --> Astro[astro.py] --> MTA_A[(30MTA/40astro)]
        SRC --> CV[pipe_opencv.py] --> MTA_CV[(30MTA/60opencv)]
    end

    Phase2 --> Phase3

    subgraph Phase3 [Phase 3: Validation & Quality Control]
        MTA_H & MTA_W & MTA_A & MTA_CV & Hash & EXIF --> Val[validator.py]
        Val --> Audit{Audit Clean?}
        Audit -- No --> TUI[manager.py Remediation]
        TUI --> Val
        Audit -- Yes --> DBAudit[db_audit.py]
    end

    Phase3 --> Phase4

    subgraph Phase4 [Phase 4: DB Injection]
        DBAudit --> Packaging[postgres_pilot_ingest.py]
        Packaging --> CSV[(CSV Staging)]
        CSV --> Load[bulk_load.py]
        Load --> DB[(PostgreSQL)]
    end
```

## Procedure Notes
- **Staging Resiliency:** Files failing decode preflight are skipped and documented without halting the batch.
- **In-flight Hashing:** SHA-256 is calculated during the copy stream to eliminate redundant disk I/O.
- **Metadata Persistence:** `00hash` and `10exif` JSONs are written immediately upon successful staging.
- **Error Tracking:** 
    - `91ERR/`: Detailed logs for corruptions and copy failures.
    - `92MSG/`: High-level alerts for operator attention.
