#!/usr/bin/env python3
import os
import re
import argparse
import time
import json
import random
import fcntl
from gspread.utils import rowcol_to_a1
from datetime import datetime
from typing import Dict, Any, Optional, List
import gspread
# ----------------------------------------------------------------------
# Default configuration
# ----------------------------------------------------------------------
DEFAULT_DATA_DIR = "/home/cold/data/"
DEFAULT_LOG_DIR = "/home/cold/daq/online/logs/"
# Google Sheet
SERVICE_ACCOUNT_JSON = "/home/.logbook-478712-cffc1d289aa8.json"
SHEET_KEY = "1dBHc4fwQgmx092ohra6Y-ueF_BpOPVk26BNhi5dCRnM"
WORKSHEET_NAME = "log"
LOG_FILE: Optional[str] = None
# ----------------------------------------------------------------------
# Logging
# ----------------------------------------------------------------------
def init_log(log_dir: str) -> str:
    """
    Crea il nome del logfile marcato con data e ora.
    Esempio:
        /home/cold/daq/online/logs/rucio_cleanup_20260721_184523.log
    """
    global LOG_FILE
    os.makedirs(log_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    LOG_FILE = os.path.join(
        log_dir,
        f"rucio_cleanup_{timestamp}.log"
    )
    return LOG_FILE
def log(msg: str, dmp_on_file: bool = True, verbose: bool = True) -> None:
    ts = datetime.now().isoformat(timespec="seconds")
    line = f"{ts} {msg}"
    if verbose:
        print(line)
    if dmp_on_file and LOG_FILE:
        with open(LOG_FILE, "a") as f:
            f.write(line + "\n")
# ----------------------------------------------------------------------
# Google Sheet helpers
# ----------------------------------------------------------------------
def parse_rucio_status(raw: Any) -> Optional[int]:
    try:
        value = float(str(raw).strip())
        return int(value) if value in (0, 1) else None
    except (ValueError, TypeError):
        return None

def ensure_local_file_column(ws) -> List[str]:
    """
    Verifica gli header del Google Sheet.
    Se la colonna 'local_file' non esiste, viene aggiunta
    automaticamente in fondo.
    Restituisce la lista aggiornata degli header.
    """
    headers = ws.row_values(1)
    if not headers:
        raise RuntimeError("Il Google Sheet non contiene una riga di header.")
    required = ["filename", "rucio_status"]
    missing = [h for h in required if h not in headers]
    if missing:
        raise RuntimeError(
            f"Colonne obbligatorie mancanti nello sheet: {missing}. "
            f"Header trovati: {headers}"
        )
    if "local_file" not in headers:
        new_col = len(headers) + 1
        log(
            f"Google Sheet: colonna 'local_file' non presente -> "
            f"aggiunta nella colonna {new_col}"
        )
        ws.update_cell(1, new_col, "local_file")
        headers.append("local_file")
    return headers
def find_col(headers: List[str], col_name: str) -> int:
    """
    Restituisce il numero di colonna Google Sheet (1-based).
    """
    try:
        return headers.index(col_name) + 1
    except ValueError:
        raise RuntimeError(
            f"Colonna '{col_name}' non trovata nello sheet. "
            f"Header: {headers}"
        )
def build_sheet_index(ws) -> Dict[str, Dict[str, Any]]:
    """
    Costruisce un indice:
        filename -> {
            "row": ...,
            "rucio_status": ...,
            "local_file": ...,
            "record": ...
        }
    Il filename atteso nello sheet è, per esempio:
        run00591.mid.gz
    """
    records = ws.get_all_records()
    index: Dict[str, Dict[str, Any]] = {}
    for i, rec in enumerate(records, start=2):
        fname = str(rec.get("filename", "")).strip()
        if not fname:
            continue
        if fname in index:
            raise RuntimeError(f"Filename duplicato nel logbook: {fname}")
        index[fname] = {
            "row": i,
            "rucio_status": rec.get("rucio_status", ""),
            "local_file": rec.get("local_file", ""),
            "record": rec,
        }
    return index
def normalize_run(run_arg: str) -> str:
    """
    Accetta:
        591
        00591
        run00591
        run00591.mid.gz
    e restituisce:
        run00591
    """
    value = str(run_arg).strip()
    if value.lower().startswith("run"):
        value = value[3:]
    for suffix in [
        ".mid.gz",
        ".mid.crc32c",
        ".crc32c",
    ]:
        if value.endswith(suffix):
            value = value[:-len(suffix)]
            break
    if not value.isdigit():
        raise ValueError(
            f"Numero di run non valido: {run_arg}"
        )
    return f"run{int(value):05d}"
def run_number(run_name: str) -> int:
    """
    Converte:
        run00591
    in:
        591
    """
    return int(run_name[3:])
def files_for_run(data_dir: str, run_name: str) -> List[str]:
    """
    Restituisce i tre possibili file associati al run:
        runXXXXX.mid.gz
        runXXXXX.mid.crc32c
        runXXXXX.crc32c
    """
    return [
        os.path.join(data_dir, f"{run_name}.mid.gz"),
        os.path.join(data_dir, f"{run_name}.mid.crc32c"),
        os.path.join(data_dir, f"{run_name}.crc32c"),
    ]
def discover_runs(data_dir: str) -> List[str]:
    """
    Cerca nella directory tutti i run che abbiano almeno uno
    dei file:
        runXXXXX.mid.gz
        runXXXXX.mid.crc32c
        runXXXXX.crc32c
    """
    patterns = [
        re.compile(r"^(run\d+)\.mid\.gz$"),
        re.compile(r"^(run\d+)\.mid\.crc32c$"),
        re.compile(r"^(run\d+)\.crc32c$"),
    ]
    runs = set()
    try:
        entries = os.listdir(data_dir)
    except OSError as e:
        raise RuntimeError(
            f"Impossibile leggere la directory {data_dir}: {e}"
        ) from e
    for fname in entries:
        for pattern in patterns:
            match = pattern.match(fname)
            if match:
                runs.add(match.group(1))
                break
    return sorted(
        runs,
        key=run_number
    )
# ----------------------------------------------------------------------
# Cleanup
# ----------------------------------------------------------------------
def retry(call):
    for attempt in range(7):
        try:
            return call()
        except gspread.exceptions.APIError as exc:
            code = getattr(exc.response, "status_code", None)
            if code not in (429, 500, 502, 503, 504) or attempt == 6:
                raise
            delay = min(60, 2 ** (attempt + 1)) + random.random()
            log(f"RETRY: HTTP {code}, attesa {delay:.1f} s")
            time.sleep(delay)


def save_journal(path, pending):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(sorted(pending), f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fd = os.open(os.path.dirname(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def absent(data_dir, run):
    # lstat: errors other than missing must not be interpreted as absence.
    for path in files_for_run(data_dir, run):
        try:
            os.lstat(path)
            return False
        except FileNotFoundError:
            pass
    return True


def main():
    parser = argparse.ArgumentParser(description="Cleanup locale con journal e aggiornamenti batch del logbook")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("run", nargs="?")
    modes.add_argument("--all", action="store_true")
    modes.add_argument("--range", dest="run_range", nargs=2, metavar=("START", "END"))
    modes.add_argument("--reconcile-log", metavar="LOG", help="Recupera solo i run con errori di aggiornamento nel log indicato; non cancella file")
    parser.add_argument("-d", "--directory", default=DEFAULT_DATA_DIR)
    parser.add_argument("--log-dir", default=DEFAULT_LOG_DIR)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    data_dir = os.path.realpath(args.directory)
    log_dir = os.path.abspath(args.log_dir)
    init_log(log_dir)
    try:
        if not os.path.isdir(data_dir):
            raise RuntimeError(f"Directory non disponibile: {data_dir}")
        # One journal per data directory; prevent concurrent manual invocations.
        import hashlib
        key = hashlib.sha256(data_dir.encode()).hexdigest()[:16]
        journal = os.path.join(log_dir, f"rucio_cleanup_pending_{key}.json")
        with open(journal + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return process(args, data_dir, journal)
    except Exception as exc:
        log(f"ERROR: {exc}")
        return 1


def process(args, data_dir, journal):
    pending = set()
    if os.path.exists(journal):
        with open(journal) as f:
            pending = set(json.load(f))
        if any(normalize_run(run) != run for run in pending):
            raise RuntimeError("Journal non valido")
    gc = retry(lambda: gspread.service_account(filename=SERVICE_ACCOUNT_JSON))
    sh = retry(lambda: gc.open_by_key(SHEET_KEY))
    ws = retry(lambda: sh.worksheet(WORKSHEET_NAME))
    headers = retry(lambda: ws.row_values(1))
    if not {"filename", "rucio_status"}.issubset(headers):
        raise RuntimeError("Header obbligatori mancanti")
    if "local_file" not in headers:
        if not args.dry_run:
            retry(lambda: ws.update_cell(1, len(headers) + 1, "local_file"))
        headers.append("local_file")
    index = retry(lambda: build_sheet_index(ws))
    removed = missing = skipped = errors = updated = 0
    if args.reconcile_log:
        pattern = re.compile(r"ERROR: impossibile aggiornare local_file per (run\d+)\.mid\.gz")
        with open(args.reconcile_log) as f:
            runs = sorted({normalize_run(m.group(1)) for line in f for m in pattern.finditer(line)}, key=run_number)
    elif args.all:
        runs = discover_runs(data_dir)
    elif args.run_range:
        start, end = [run_number(normalize_run(x)) for x in args.run_range]
        if start > end:
            raise ValueError("Range non valido")
        runs = [f"run{n:05d}" for n in range(start, end + 1)]
    else:
        runs = [normalize_run(args.run)]
    log(f"Directory dati: {data_dir}; runs={len(runs)}; pending={len(pending)}; dry_run={args.dry_run}")
    for run in runs:
        record = index.get(run + ".mid.gz")
        if not record or parse_rucio_status(record["rucio_status"]) not in (0, 1):
            log(f"SKIP: {run}: rucio_status non autorizzato o filename assente")
            skipped += 1
            continue
        if args.reconcile_log:
            if absent(data_dir, run):
                pending.add(run)
                if not args.dry_run:
                    save_journal(journal, pending)
            else:
                log(f"SKIP: {run}: file ancora presenti; nessuna cancellazione in reconcile")
                skipped += 1
            continue
        if absent(data_dir, run):
            log(f"MISSING: {run}: nessun file locale")
            missing += 3
            continue
        if not args.dry_run:
            # Persist the intent BEFORE removing any files.
            pending.add(run)
            save_journal(journal, pending)
        for path in files_for_run(data_dir, run):
            try:
                os.lstat(path)
                if args.dry_run:
                    log(f"DRY-RUN: rm {path}")
                else:
                    os.remove(path)
                    log(f"REMOVED: {path}")
                removed += 1
            except FileNotFoundError:
                missing += 1
            except OSError as exc:
                errors += 1
                log(f"ERROR: {path}: {exc}")
    # Refresh the row mapping before writing; never store row numbers in journal.
    if pending:
        index = retry(lambda: build_sheet_index(ws))
        headers_now = retry(lambda: ws.row_values(1))
        if "local_file" in headers_now:
            col = find_col(headers_now, "local_file")
        elif args.dry_run:
            col = len(headers_now) + 1
        else:
            raise RuntimeError("Colonna local_file scomparsa")
        batch = []
        confirmed = set()
        for run in sorted(pending, key=run_number):
            record = index.get(run + ".mid.gz")
            if not record or parse_rucio_status(record["rucio_status"]) not in (0, 1) or not absent(data_dir, run):
                log(f"PENDING: {run}: verifica non superata; journal conservato")
                errors += 1
                continue
            if str(record["local_file"]).strip() not in ("0", "0.0"):
                batch.append({"range": rowcol_to_a1(record["row"], col), "values": [[0]]})
            confirmed.add(run)
            log(f"{'DRY-RUN' if args.dry_run else 'READY'}: {run} -> local_file=0")
        if not args.dry_run:
            if batch:
                retry(lambda: ws.batch_update(batch, value_input_option="RAW"))
                updated = len(batch)
            pending.difference_update(confirmed)
            save_journal(journal, pending)
        else:
            log(f"DRY-RUN: {len(batch)} aggiornamenti batch previsti per i pending")
    log(f"Done. runs_checked={len(runs)}, {'would_remove' if args.dry_run else 'removed'}={removed}, missing={missing}, skipped_runs={skipped}, local_file_updated={updated}, pending={len(pending)}, errors={errors}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
