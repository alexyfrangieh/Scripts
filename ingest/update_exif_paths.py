#!/usr/bin/env python3
"""Rectify ingestion metadata paths for the new /10SRC layout.

The script updates EXIF JSON `SourceFile` pointers, optionally enriches
histogram/context metadata with relative path breadcrumbs, and can be wired
into the ingest pre-flight process as a "rectifier" stage.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Tuple, List, Set

# Default project scaffolding
DEFAULT_PROJECT_ROOT = Path('/mnt/raid0/Qornet')
DEFAULT_IMAGE_SUBDIR = Path('10SRC')
DEFAULT_METADATA_ROOT = Path('30MTA')
DEFAULT_EXIF_SUBDIR = DEFAULT_METADATA_ROOT / '10exif'
DEFAULT_ANALYSIS_SUBDIR = DEFAULT_METADATA_ROOT / '20histo'
DEFAULT_CONTEXT_SUBDIR = DEFAULT_METADATA_ROOT / '30weather'
DEFAULT_LOG_SUBDIR = Path('90LOG')


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', type=Path, default=DEFAULT_PROJECT_ROOT,
                        help='Root directory containing the standard scaffold (10SRC, 30MTA, 90LOG).')
    parser.add_argument('--image-root', type=Path, default=None,
                        help='Override the images root (defaults to <project-root>/10SRC).')
    parser.add_argument('--exif-root', type=Path, default=None,
                        help='Override the EXIF JSON root (defaults to <project-root>/30MTA/10exif).')
    parser.add_argument('--analysis-root', type=Path, default=None,
                        help='Override the histogram JSON root (defaults to <project-root>/30MTA/20histo).')
    parser.add_argument('--context-root', type=Path, default=None,
                        help='Override the weather/context JSON root (defaults to <project-root>/30MTA/30weather).')
    parser.add_argument('--skip-analysis', action='store_true',
                        help='Skip histogram companion rectification.')
    parser.add_argument('--skip-context', action='store_true',
                        help='Skip weather/context companion rectification.')
    parser.add_argument('--interactive', action='store_true',
                        help='Prompt for directory roots instead of relying solely on flags.')
    parser.add_argument('--list-processes', action='store_true',
                        help='List immediate subdirectories under <project-root>/30MTA and exit.')
    parser.add_argument('--log-dir', type=Path, default=None,
                        help='Directory for diff reports (default: <project-root>/90LOG).')
    parser.add_argument('--no-log', action='store_true',
                        help='Disable writing diff report files.')
    parser.add_argument('--dry-run', action='store_true',
                        help='Scan and report without modifying files.')
    parser.add_argument('--limit', type=int, default=None,
                        help='Optional max number of JSON files to process per dataset (for testing).')
    return parser.parse_args()


def expand_path(path: Path) -> Path:
    return path.expanduser()


def default_from_project(project_root: Path, subdir: Path) -> Path:
    return project_root / subdir


def compute_strip_prefixes(project_root: Path) -> List[Tuple[str, ...]]:
    """Produce tuples that represent absolute path components to trim."""
    prefixes = []
    # Current project root
    parts = tuple(part for part in project_root.parts if part and part != project_root.anchor)
    if parts: prefixes.append(parts)
    
    # Common legacy/staging roots
    legacy_roots = [
        Path("/mnt/pool/sohdo/harvest_staging"),
        Path("/mnt/pool/sohdo"),
        Path("/mnt/raid0/Qornet"),
    ]
    for lr in legacy_roots:
        lr_parts = tuple(part for part in lr.parts if part and part != lr.anchor)
        if lr_parts: prefixes.append(lr_parts)
        
    return prefixes


def prepare_paths(args: argparse.Namespace) -> None:
    args.project_root = expand_path(args.project_root)

    if args.image_root is None:
        args.image_root = default_from_project(args.project_root, DEFAULT_IMAGE_SUBDIR)
    else:
        args.image_root = expand_path(args.image_root)

    if args.exif_root is None:
        args.exif_root = default_from_project(args.project_root, DEFAULT_EXIF_SUBDIR)
    else:
        args.exif_root = expand_path(args.exif_root)

    if args.analysis_root is None:
        args.analysis_root = default_from_project(args.project_root, DEFAULT_ANALYSIS_SUBDIR)
    else:
        args.analysis_root = expand_path(args.analysis_root)

    if args.context_root is None:
        args.context_root = default_from_project(args.project_root, DEFAULT_CONTEXT_SUBDIR)
    else:
        args.context_root = expand_path(args.context_root)

    try:
        args.image_prefix_candidates = sorted(
            child.name for child in args.image_root.iterdir() if child.is_dir()
        )
    except OSError:
        args.image_prefix_candidates = []

    if args.log_dir is not None:
        args.log_dir = expand_path(args.log_dir)

    if not args.no_log and args.log_dir is None:
        args.log_dir = default_from_project(args.project_root, DEFAULT_LOG_SUBDIR)

    args.strip_prefixes = compute_strip_prefixes(args.project_root)

def load_json(path: Path) -> Dict[str, Any]:
    with path.open('r', encoding='utf-8') as fh:
        return json.load(fh)


def atomic_write(path: Path, payload: Dict[str, Any]) -> None:
    temp_path = path.with_suffix(path.suffix + '.tmp')
    with temp_path.open('w', encoding='utf-8') as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
        fh.write('\n')
    temp_path.replace(path)


def iter_with_limit(paths: Iterable[Path], limit: Optional[int]) -> Iterable[Path]:
    if limit is None:
        return paths
    from itertools import islice
    return islice(paths, limit)


def normalize_relative_path(relative: Path, strip_prefixes: Iterable[Tuple[str, ...]]) -> Path:
    """Strip absolute path prefixes accidentally embedded in metadata trees."""
    parts = relative.parts
    for prefix in strip_prefixes:
        if not prefix:
            continue
        plen = len(prefix)
        if len(parts) >= plen and tuple(parts[:plen]) == prefix:
            return Path(*parts[plen:])
    return relative


def prompt_path(prompt: str, current: Path) -> Path:
    """Interactive helper that lets operators override a default path."""
    entered = input(f"{prompt} [{current}]: ").strip()
    if not entered:
        return current
    return Path(entered).expanduser()


def list_metadata_processes(metadata_root: Path) -> None:
    """List immediate metadata process directories under 30MTA."""
    print(f"Metadata root: {metadata_root}")
    if not metadata_root.exists():
        print('!! Metadata root not found')
        return

    try:
        entries = sorted(child for child in metadata_root.iterdir() if child.is_dir())
    except OSError as exc:  # noqa: BLE001
        print(f"!! Failed to enumerate metadata processes: {exc}")
        return

    if not entries:
        print('No process directories found.')
        return

    for child in entries:
        print(f"- {child.name}/")


def ensure_exif_meta(data: Dict[str, Any], image_rel: str) -> bool:
    """Ensure EXIF metadata carries the relative path breadcrumb."""
    meta = data.get('exif_meta')
    if isinstance(meta, dict):
        meta_dict = meta
    else:
        meta_dict = {}

    changed = False
    if meta_dict.get('image_rel_path') != image_rel:
        meta_dict['image_rel_path'] = image_rel
        changed = True
    if 'rectified_at' not in meta_dict:
        meta_dict['rectified_at'] = datetime.now(timezone.utc).isoformat()
        changed = True

    if meta is not meta_dict:
        data['exif_meta'] = meta_dict
        changed = True

    return changed


def rectify_exif(args: argparse.Namespace) -> Tuple[Dict[str, int], List[str], List[str], Set[str]]:
    stats = {
        'total': 0,
        'updated': 0,
        'already_new': 0,
        'missing_source_field': 0,
        'missing_image': 0,
        'unmapped_source': 0,
        'errors': 0,
    }
    missing_samples: List[str] = []
    missing_all: Set[str] = set()
    processed_rel: Set[str] = set()

    exif_files = iter_with_limit(args.exif_root.rglob('*.json'), args.limit)

    for json_path in exif_files:
        stats['total'] += 1
        try:
            raw_data = load_json(json_path)
            if isinstance(raw_data, list) and len(raw_data) > 0:
                data = {"exif": raw_data[0]}
            elif isinstance(raw_data, dict):
                data = raw_data
            else:
                stats['errors'] += 1
                print(f"!! Invalid JSON structure in {json_path}")
                continue
        except Exception as exc:  # noqa: BLE001
            stats['errors'] += 1
            print(f"!! Failed to parse {json_path}: {exc}")
            continue

        exif_payload = data.get('exif')
        if not isinstance(exif_payload, dict):
            stats['errors'] += 1
            print(f"!! Missing exif object in {json_path}")
            continue

        source_file = exif_payload.get('SourceFile')
        if not isinstance(source_file, str) or not source_file:
            stats['missing_source_field'] += 1
            continue

        normalized_source = source_file.replace('\\', '/')
        source_path = Path(normalized_source)

        relative_path: Optional[Path] = None
        if source_path.is_absolute():
            try:
                relative_path = source_path.relative_to(args.image_root)
                stats['already_new'] += 1
            except ValueError:
                relative_path = None
        else:
            relative_path = source_path

        if relative_path is None:
            stats['unmapped_source'] += 1
            print(f"!! Source path outside expected roots: {source_file}")
            continue

        relative = relative_path.as_posix().lstrip('/\\')
        if not relative:
            stats['unmapped_source'] += 1
            print(f"!! Unable to derive relative path for {source_file}")
            continue

        relative_path_obj = Path(relative)
        new_abs_path = args.image_root / relative_path_obj
        if not new_abs_path.exists() and args.image_prefix_candidates:
            for prefix in args.image_prefix_candidates:
                prefixed_relative = Path(prefix) / relative_path_obj
                candidate_path = args.image_root / prefixed_relative
                if candidate_path.exists():
                    relative_path_obj = prefixed_relative
                    relative = relative_path_obj.as_posix()
                    new_abs_path = candidate_path
                    break

        processed_rel.add(relative)

        if not new_abs_path.exists():
            stats['missing_image'] += 1
            print(f"!! Image missing for {json_path}: {new_abs_path}")
            missing_all.add(relative)
            if len(missing_samples) < 40:
                missing_samples.append(relative)
            # Still update JSON so ingest can flag diff, but record missing

        # Update payload only when changes are required
        new_abs_str = str(new_abs_path)
        changed = False

        if exif_payload.get('SourceFile') != new_abs_str:
            exif_payload['SourceFile'] = new_abs_str
            changed = True
        if exif_payload.get('SourceFileRel') != relative:
            exif_payload['SourceFileRel'] = relative
            changed = True

        if ensure_exif_meta(data, relative):
            changed = True

        if not changed:
            continue

        if args.dry_run:
            stats['updated'] += 1
            continue

        try:
            atomic_write(json_path, data)
            stats['updated'] += 1
        except Exception as exc:  # noqa: BLE001
            stats['errors'] += 1
            print(f"!! Failed to write {json_path}: {exc}")

    return stats, missing_samples, sorted(missing_all), processed_rel


def ensure_meta_paths(
    data: Dict[str, Any],
    image_rel: str,
    json_rel: str,
    legacy_json_rel: Optional[str] = None,
    preferred_meta_keys: Iterable[str] = (),
) -> Tuple[bool, str]:
    """Ensure companion metadata dictionaries carry path breadcrumbs."""
    meta_key: Optional[str] = None
    meta_dict: Optional[Dict[str, Any]] = None

    for key in preferred_meta_keys:
        candidate = data.get(key)
        if isinstance(candidate, dict):
            meta_key = key
            meta_dict = candidate
            break

    if meta_key is None:
        for key, value in data.items():
            if key.endswith('_meta') and isinstance(value, dict):
                meta_key = key
                meta_dict = value
                break

    if meta_key is None:
        preferred_list = list(preferred_meta_keys)
        if preferred_list:
            meta_key = preferred_list[0]
        else:
            meta_key = 'meta'
        meta_dict = {}

    if not isinstance(meta_dict, dict):
        meta_dict = {}

    changed = False
    if meta_dict.get('image_rel_path') != image_rel:
        meta_dict['image_rel_path'] = image_rel
        changed = True
    if meta_dict.get('json_rel_path') != json_rel:
        meta_dict['json_rel_path'] = json_rel
        changed = True
    if legacy_json_rel and meta_dict.get('legacy_json_rel_path') != legacy_json_rel:
        meta_dict['legacy_json_rel_path'] = legacy_json_rel
        changed = True
    if 'rectified_at' not in meta_dict:
        meta_dict['rectified_at'] = datetime.now(timezone.utc).isoformat()
        changed = True

    if data.get(meta_key) is not meta_dict:
        data[meta_key] = meta_dict
        changed = True

    return changed, meta_key


def rectify_companion(root: Path, image_root: Path, dataset: str,
                      preferred_meta_keys: Iterable[str], dry_run: bool,
                      limit: Optional[int], strip_prefixes: Iterable[Tuple[str, ...]],
                      image_prefix_candidates: Iterable[str]) -> Tuple[Dict[str, int], List[str], List[str], Set[str]]:
    stats = {
        'total': 0,
        'updated': 0,
        'missing_image': 0,
        'errors': 0,
        'prefix_stripped': 0,
        'skipped_missing_root': int(not root.exists()),
    }
    missing_samples: List[str] = []
    missing_all: Set[str] = set()
    processed_rel: Set[str] = set()

    if not root.exists():
        return stats, [], [], set()

    files = iter_with_limit(root.rglob('*.json'), limit)
    for json_path in files:
        stats['total'] += 1
        try:
            data = load_json(json_path)
        except Exception as exc:  # noqa: BLE001
            stats['errors'] += 1
            print(f"!! [{dataset}] Failed to parse {json_path}: {exc}")
            continue

        try:
            relative_json = json_path.relative_to(root)
        except ValueError:
            stats['errors'] += 1
            print(f"!! [{dataset}] Path outside root: {json_path}")
            continue

        normalized_json = normalize_relative_path(relative_json, strip_prefixes)
        if normalized_json != relative_json:
            stats['prefix_stripped'] += 1

        relative_image_path = normalized_json.with_suffix('.jpg')
        resolved_relative_path = relative_image_path
        resolved_image_path = image_root / resolved_relative_path

        if not resolved_image_path.exists():
            for prefix in image_prefix_candidates:
                prefixed_relative = Path(prefix) / relative_image_path
                candidate_path = image_root / prefixed_relative
                if candidate_path.exists():
                    resolved_relative_path = prefixed_relative
                    resolved_image_path = candidate_path
                    break

        relative_image = resolved_relative_path.as_posix()
        json_rel = normalized_json.as_posix()
        processed_rel.add(relative_image)

        if not resolved_image_path.exists():
            stats['missing_image'] += 1
            missing_all.add(relative_image)
            if len(missing_samples) < 40:
                missing_samples.append(relative_image)

        legacy_rel = relative_json.as_posix() if normalized_json != relative_json else None
        changed, _ = ensure_meta_paths(
            data,
            relative_image,
            json_rel,
            legacy_rel,
            preferred_meta_keys,
        )
        if not changed:
            continue

        stats['updated'] += 1
        if dry_run:
            continue

        try:
            atomic_write(json_path, data)
        except Exception as exc:  # noqa: BLE001
            stats['errors'] += 1
            print(f"!! [{dataset}] Failed to write {json_path}: {exc}")

    return stats, missing_samples, sorted(missing_all), processed_rel


def collect_image_inventory(image_root: Path) -> Set[str]:
    images: Set[str] = set()
    for path in image_root.rglob('*'):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {'.jpg', '.jpeg'}:
            continue
        relative = path.relative_to(image_root).as_posix()
        images.add(relative)
    return images


def write_report(log_dir: Path, name: str, rows: Iterable[str]) -> Optional[Path]:
    rows = list(rows)
    if not rows:
        return None
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / name
    with path.open('w', encoding='utf-8') as fh:
        for row in rows:
            fh.write(f"{row}\n")
    return path


def main() -> None:
    args = parse_args()

    if args.interactive:
        print('--- Interactive Path Selection ---')
        print('Press Enter to accept the default shown in brackets.')
        args.project_root = prompt_path('Project root (contains 10SRC, 30MTA, 90LOG)', args.project_root)

        image_default = args.image_root or default_from_project(args.project_root, DEFAULT_IMAGE_SUBDIR)
        args.image_root = prompt_path('Image root (absolute)', image_default)

        exif_default = args.exif_root or default_from_project(args.project_root, DEFAULT_EXIF_SUBDIR)
        args.exif_root = prompt_path('EXIF metadata root (30MTA/10exif equivalent)', exif_default)
        if not args.skip_analysis:
            analysis_default = args.analysis_root or default_from_project(args.project_root, DEFAULT_ANALYSIS_SUBDIR)
            args.analysis_root = prompt_path('Histogram metadata root (30MTA/20histo)', analysis_default)
        if not args.skip_context:
            context_default = args.context_root or default_from_project(args.project_root, DEFAULT_CONTEXT_SUBDIR)
            args.context_root = prompt_path('Context/weather metadata root (30MTA/30weather)', context_default)
        if not args.no_log:
            suggested_log = args.log_dir or default_from_project(args.project_root, DEFAULT_LOG_SUBDIR)
            args.log_dir = prompt_path('Diff report directory', suggested_log)
        print('---------------------------------\n')

    prepare_paths(args)

    metadata_root = args.exif_root.parent if args.exif_root.parent != args.exif_root else default_from_project(args.project_root, DEFAULT_METADATA_ROOT)

    if args.list_processes:
        list_metadata_processes(metadata_root)
        return

    if not args.exif_root.exists():
        raise SystemExit(f"EXIF root not found: {args.exif_root}")
    if not args.image_root.exists():
        raise SystemExit(f"Image root not found: {args.image_root}")

    exif_stats, exif_missing_samples, exif_missing_all, exif_relatives = rectify_exif(args)

    exif_root_resolved = args.exif_root.resolve()
    companion_results: List[Dict[str, Any]] = []
    skip_paths: Set[Path] = set()
    label_map: Dict[Path, str] = {}
    preferred_meta_map: Dict[Path, Tuple[str, ...]] = {}

    def register_dataset(path: Optional[Path], label: str, prefs: Tuple[str, ...], skip: bool) -> None:
        if path is None:
            return
        resolved = path.resolve()
        label_map[resolved] = label
        preferred_meta_map[resolved] = prefs
        if skip:
            skip_paths.add(resolved)

    register_dataset(args.analysis_root, 'analysis', ('histogram_meta',), args.skip_analysis)
    register_dataset(args.context_root, 'context', ('weather_meta',), args.skip_context)

    if metadata_root.exists():
        for child in sorted(metadata_root.iterdir()):
            if not child.is_dir():
                continue
            resolved_child = child.resolve()
            if resolved_child == exif_root_resolved:
                continue
            if resolved_child in skip_paths:
                continue
            try:
                has_json = next(child.rglob('*.json'), None) is not None
            except OSError as exc:  # noqa: BLE001
                print(f"!! [{child.name}] Failed to enumerate JSON files: {exc}")
                continue
            if not has_json:
                continue

            label = label_map.get(resolved_child, child.name)
            preferred_meta = preferred_meta_map.get(resolved_child, ())
            stats, missing_samples, missing_all, relatives = rectify_companion(
                child,
                args.image_root,
                label,
                preferred_meta,
                args.dry_run,
                args.limit,
                args.strip_prefixes,
                args.image_prefix_candidates,
            )
            companion_results.append({
                'label': label,
                'slug': child.name,
                'stats': stats,
                'missing_samples': missing_samples,
                'missing_all': missing_all,
                'relatives': relatives,
                'resolved_path': resolved_child,
            })

    processed_paths = {entry['resolved_path'] for entry in companion_results}
    for resolved_path, label in label_map.items():
        if resolved_path in processed_paths or resolved_path in skip_paths or resolved_path == exif_root_resolved:
            continue
        root = resolved_path
        if not root.exists():
            continue
        try:
            has_json = next(root.rglob('*.json'), None) is not None
        except OSError as exc:  # noqa: BLE001
            print(f"!! [{label}] Failed to enumerate JSON files: {exc}")
            continue
        if not has_json:
            continue

        preferred_meta = preferred_meta_map.get(resolved_path, ())
        stats, missing_samples, missing_all, relatives = rectify_companion(
            root,
            args.image_root,
            label,
            preferred_meta,
            args.dry_run,
            args.limit,
            args.strip_prefixes,
            args.image_prefix_candidates,
        )
        companion_results.append({
            'label': label,
            'slug': root.name,
            'stats': stats,
            'missing_samples': missing_samples,
            'missing_all': missing_all,
            'relatives': relatives,
            'resolved_path': resolved_path,
        })

    limited_scan = args.limit is not None
    images_without_exif: List[str] = []
    if not limited_scan:
        image_inventory = collect_image_inventory(args.image_root)
        images_without_exif = sorted(image_inventory - exif_relatives)
        for entry in companion_results:
            stats = entry['stats']
            if stats.get('skipped_missing_root', 0):
                entry['images_without'] = []
                continue
            entry['images_without'] = sorted(image_inventory - entry['relatives'])

    print('\nSummary: EXIF')
    for key in sorted(exif_stats):
        print(f"  {key:>22}: {exif_stats[key]}")
    if exif_missing_samples:
        print('  Missing image samples:')
        for rel in exif_missing_samples:
            print(f'    - {rel}')
    if images_without_exif:
        print(f"  Images lacking EXIF JSON: {len(images_without_exif)}")

    for entry in companion_results:
        label = entry['label']
        slug = entry['slug']
        suffix = f" ({slug})" if slug != label else ''
        print(f"\nSummary: {label}{suffix}")
        stats = entry['stats']
        for key in sorted(stats):
            print(f"  {key:>22}: {stats[key]}")
        missing_samples = entry['missing_samples']
        if missing_samples:
            print('  Missing image samples:')
            for rel in missing_samples:
                print(f'    - {rel}')
        images_without = entry.get('images_without') or []
        if images_without:
            print(f"  Images lacking {slug} JSON: {len(images_without)}")

    if limited_scan:
        print('\nInventory diff skipped: run without --limit for full comparison.')

    if not args.no_log:
        if limited_scan:
            print('\nDiff reports skipped because --limit was used during this run.')
            return
        reports: List[Path] = []
        maybe = write_report(args.log_dir, 'missing_images_exif.txt', exif_missing_all)
        if maybe:
            reports.append(maybe)

        maybe = write_report(args.log_dir, 'images_without_exif_json.txt', images_without_exif)
        if maybe:
            reports.append(maybe)

        for entry in companion_results:
            slug_safe = entry['slug'].replace(' ', '_')
            maybe = write_report(args.log_dir, f'missing_images_{slug_safe}.txt', entry['missing_all'])
            if maybe:
                reports.append(maybe)
            images_without = entry.get('images_without') or []
            if images_without:
                maybe = write_report(args.log_dir, f'images_without_{slug_safe}_json.txt', images_without)
                if maybe:
                    reports.append(maybe)

        if reports:
            print('\nDiff reports written to:')
            for path in reports:
                print(f'  - {path}')
        else:
            print('\nNo diff reports were generated (no discrepancies found).')


if __name__ == '__main__':
    main()
