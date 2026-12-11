#!/usr/bin/env python3

import warnings
warnings.simplefilter("ignore", FutureWarning)

import os
import glob
import subprocess
from datetime import datetime
from typing import Dict, Any, List, Tuple, Optional

from dotenv import load_dotenv
import requests
import gspread


# ----------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------

DATA_DIR = "/home/cold/data/"
PATTERN = "run*.mid.gz"

LOG = "/home/cold/daq/online/logs/rucio_reupload.log"

# Google Sheet
SERVICE_ACCOUNT_JSON = "/home/.logbook-478712-cffc1d289aa8.json"
SHEET_KEY = "1dBHc4fwQgmx092ohra6Y-ueF_BpOPVk26BNhi5dCRnM"
WORKSHEET_NAME = "log"


# ----------------------------------------------------------------------
# Logging
# ----------------------------------------------------------------------

def log(
    msg: str,
    dmp_on_file: bool = True,
    verbose: bool = True
) -> None:
    """
    Scrive un messaggio a video e, normalmente, nel logfile.
    """

    ts = datetime.now().isoformat(timespec="seconds")
    line = f"{ts} {msg}"

    if verbose:
        print(line)

    if dmp_on_file:
        os.makedirs(
            os.path.dirname(LOG),
            exist_ok=True
        )

        with open(LOG, "a") as f:
            f.write(line + "\n")


# ----------------------------------------------------------------------
# Storage IAM token
# ----------------------------------------------------------------------

def get_storage_access_token(
    config_path: str = "/home/.storage.env"
) -> Optional[str]:
    """
    Ottiene un access token IAM utilizzando il refresh token
    configurato nel file .storage.env.
    """

    if not load_dotenv(config_path):
        log(
            f"ERROR: file {config_path} non trovato "
            f"o impossibile da caricare."
        )
        return None

    required_variables = [
        "STORAGE_IAM_CLIENT_ID",
        "STORAGE_IAM_CLIENT_SECRET",
        "STORAGE_SCOPES",
        "STORAGE_REFRESH_TOKEN",
        "STORAGE_IAM_TOKEN_ENDPOINT",
    ]

    missing = [
        name
        for name in required_variables
        if not os.environ.get(name)
    ]

    if missing:
        log(
            "ERROR: variabili mancanti in "
            f"{config_path}: {missing}"
        )
        return None

    client_id = os.environ[
        "STORAGE_IAM_CLIENT_ID"
    ]

    client_secret = os.environ[
        "STORAGE_IAM_CLIENT_SECRET"
    ]

    scopes = os.environ[
        "STORAGE_SCOPES"
    ]

    refresh_token = os.environ[
        "STORAGE_REFRESH_TOKEN"
    ]

    endpoint = os.environ[
        "STORAGE_IAM_TOKEN_ENDPOINT"
    ].rstrip("/")

    try:
        response = requests.post(
            f"{endpoint}/token",
            auth=(
                client_id,
                client_secret
            ),
            data={
                "scope": scopes,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            timeout=30,
        )

        response.raise_for_status()

        token_data = response.json()

        access_token = token_data.get(
            "access_token"
        )

        if not access_token:
            log(
                "ERROR: la risposta IAM non contiene "
                "'access_token'."
            )
            return None

        return access_token

    except requests.RequestException as e:
        log(
            f"ERROR: richiesta token IAM fallita: {e}"
        )
        return None

    except ValueError as e:
        log(
            f"ERROR: risposta IAM non valida: {e}"
        )
        return None


# ----------------------------------------------------------------------
# Google Sheet helpers
# ----------------------------------------------------------------------

def get_headers(ws) -> List[str]:
    """
    Legge gli header presenti nella prima riga.

    Non verifica il loro ordine e non li confronta con una lista
    predefinita.
    """

    return ws.row_values(1)


def ensure_column(
    ws,
    column_name: str
) -> List[str]:
    """
    Legge gli header reali del Google Sheet.

    Se column_name non esiste, la aggiunge in fondo. Se necessario,
    espande prima fisicamente il numero di colonne del worksheet.

    Non effettua controlli sugli altri header.
    """

    headers = get_headers(ws)

    if column_name in headers:
        return headers

    new_col = len(headers) + 1

    log(
        f"Google Sheet: colonna '{column_name}' "
        f"non presente -> aggiunta nella colonna {new_col}"
    )

    if ws.col_count < new_col:
        log(
            f"Google Sheet: espansione colonne "
            f"da {ws.col_count} a {new_col}"
        )

        ws.resize(
            cols=new_col
        )

    ws.update_cell(
        1,
        new_col,
        column_name
    )

    headers.append(
        column_name
    )

    return headers


def build_sheet_index(
    ws
) -> Dict[str, Dict[str, Any]]:
    """
    Costruisce un indice basato sul valore della colonna filename.

    Esempio:

        index["run00591.mid.gz"] = {
            "row": 27,
            "rucio_status": 2,
            "record": {...}
        }

    Non effettua alcun controllo preventivo sull'intero header.
    """

    records = ws.get_all_records()

    index: Dict[str, Dict[str, Any]] = {}

    for row_number, rec in enumerate(
        records,
        start=2
    ):
        fname = str(
            rec.get("filename", "")
        ).strip()

        if not fname:
            continue

        index[fname] = {
            "row": row_number,
            "rucio_status": rec.get(
                "rucio_status",
                ""
            ),
            "record": rec,
        }

    return index


def find_col(
    headers: List[str],
    col_name: str
) -> int:
    """
    Restituisce il numero della colonna, usando indicizzazione
    Google Sheets 1-based.
    """

    try:
        return headers.index(
            col_name
        ) + 1

    except ValueError:
        raise RuntimeError(
            f"Colonna '{col_name}' non trovata "
            f"nel Google Sheet."
        )


def update_row_fields(
    ws,
    headers: List[str],
    row: int,
    updates: Dict[str, Any]
) -> None:
    """
    Aggiorna uno o più campi di una riga del Google Sheet.

    Le colonne sono individuate per nome negli header reali del foglio.
    """

    for field, value in updates.items():
        col = find_col(
            headers,
            field
        )

        ws.update_cell(
            row,
            col,
            value
        )


def parse_rucio_status(
    raw: Any
) -> Optional[int]:
    """
    Converte rucio_status in int in modo robusto.

    Esempi:

        1       -> 1
        1.0     -> 1
        "1"     -> 1
        "1.0"   -> 1
        ""      -> None
        None    -> None
        "N/A"   -> None
    """

    if raw is None:
        return None

    value = str(raw).strip()

    if (
        value == ""
        or value.lower() in {
            "nan",
            "none",
            "null",
            "n/a",
        }
    ):
        return None

    try:
        return int(
            float(value)
        )

    except (ValueError, TypeError):
        return None


# ----------------------------------------------------------------------
# Rucio upload
# ----------------------------------------------------------------------

def rucio_upload_gz(
    full_path_gz: str,
    bearer_token: str
) -> Tuple[int, str, str]:
    """
    Esegue il container rucio-uploader per un singolo file.
    """

    name = os.path.basename(
        full_path_gz
    )

    docker_cmd = [
        "docker",
        "run",
        "--rm",
        "-e",
        f"BEARER_TOKEN={bearer_token}",
        "-v",
        "/home/.rucio.cfg:/home/.rucio.cfg",
        "-v",
        f"{full_path_gz}:/app/{name}",
        "gmazzitelli/rucio-uploader:v0.4",
        "--file",
        f"/app/{name}",
        "--bucket",
        "data",
        "--did_name",
        f"LNF/{name}",
        "--upload_rse",
        "T1_USERDISK",
        "--transfer_rse",
        "T1_USERTAPE",
        "--account",
        "rucio-daq",
    ]

    log(
        "Running: "
        + " ".join(docker_cmd)
    )

    try:
        result = subprocess.run(
            docker_cmd,
            capture_output=True,
            text=True,
            check=False,
        )

        return (
            result.returncode,
            result.stdout,
            result.stderr,
        )

    except OSError as e:
        return (
            4,
            "",
            f"Impossibile eseguire Docker: {e}",
        )


# ----------------------------------------------------------------------
# Local file listing
# ----------------------------------------------------------------------

def list_data_files() -> List[str]:
    """
    Restituisce la lista ordinata dei file run*.mid.gz.
    """

    return sorted(
        glob.glob(
            os.path.join(
                DATA_DIR,
                PATTERN
            )
        )
    )


# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------

def main() -> int:
    files = list_data_files()

    if not files:
        log(
            f"Nessun file trovato in {DATA_DIR} "
            f"con pattern {PATTERN}"
        )
        return 0

    log(
        f"Trovati {len(files)} file: "
        f"primo={os.path.basename(files[0])} "
        f"ultimo={os.path.basename(files[-1])}"
    )

    # ------------------------------------------------------------------
    # Google Sheet
    # ------------------------------------------------------------------

    try:
        gc = gspread.service_account(
            filename=SERVICE_ACCOUNT_JSON
        )

        sh = gc.open_by_key(
            SHEET_KEY
        )

        ws = sh.worksheet(
            WORKSHEET_NAME
        )

        # Nessun controllo rigido sugli header.
        #
        # Si aggiunge soltanto rucio_messages se non esiste,
        # perché lo script deve scriverci il risultato del re-upload.
        headers = ensure_column(
            ws,
            "rucio_messages"
        )

        sheet_index = build_sheet_index(
            ws
        )

    except Exception as e:
        log(
            "ERROR: impossibile leggere o preparare "
            f"il Google Sheet: {e}"
        )
        return 1

    log(
        f"Google Sheet caricato: "
        f"{len(sheet_index)} filename indicizzati"
    )

    # ------------------------------------------------------------------
    # Token IAM
    # ------------------------------------------------------------------

    bearer_token = get_storage_access_token()

    if not bearer_token:
        log(
            "ERROR: impossibile ottenere "
            "lo storage access token."
        )
        return 1

    # ------------------------------------------------------------------
    # Counters
    # ------------------------------------------------------------------

    retried = 0
    skipped_missing = 0
    skipped_ok = 0
    updated = 0
    update_errors = 0

    # ------------------------------------------------------------------
    # File loop
    # ------------------------------------------------------------------

    for fpath in files:
        fname = os.path.basename(
            fpath
        )

        if fname not in sheet_index:
            skipped_missing += 1

            log(
                f"SKIP: {fname} non presente "
                f"nel Google Sheet."
            )

            continue

        row = sheet_index[fname][
            "row"
        ]

        raw_status = sheet_index[fname][
            "rucio_status"
        ]

        status = parse_rucio_status(
            raw_status
        )

        # Status 0 e 1 sono considerati già corretti.
        if status in (0, 1):
            skipped_ok += 1

            log(
                f"OK: {fname} "
                f"rucio_status={status} "
                f"(row {row}) -> nessuna azione"
            )

            continue

        retried += 1

        log(
            f"RETRY: {fname} "
            f"(row {row}) "
            f"rucio_status_raw='{raw_status}' "
            f"parsed={status} -> provo upload"
        )

        exit_code, out, err = rucio_upload_gz(
            fpath,
            bearer_token
        )

        now = datetime.now().isoformat(
            timespec="seconds"
        )

        note = (
            f"[{now}] "
            f"reupload exit_code={exit_code}"
        )

        if err:
            err_lines = err.strip().splitlines()

            err_short = (
                err_lines[-1]
                if err_lines
                else err.strip()
            )

            note += (
                f" stderr_last="
                f"'{err_short[:200]}'"
            )

        if out:
            out_lines = out.strip().splitlines()

            out_short = (
                out_lines[-1]
                if out_lines
                else out.strip()
            )

            note += (
                f" stdout_last="
                f"'{out_short[:200]}'"
            )

        # ------------------------------------------------------------------
        # Aggiornamento Google Sheet
        # ------------------------------------------------------------------

        try:
            update_row_fields(
                ws,
                headers,
                row,
                {
                    "rucio_status": int(exit_code),
                    "rucio_messages": note,
                }
            )

            updated += 1

            # Mantiene coerente anche l'indice in memoria.
            sheet_index[fname][
                "rucio_status"
            ] = exit_code

            log(
                f"UPDATED: {fname} "
                f"row {row} -> "
                f"rucio_status={exit_code}"
            )

        except Exception as e:
            update_errors += 1

            log(
                f"ERROR: update Google Sheet "
                f"per {fname}, row {row}: {e}"
            )

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------

    log(
        f"Done. "
        f"retried={retried}, "
        f"updated={updated}, "
        f"skipped_ok={skipped_ok}, "
        f"skipped_missing={skipped_missing}, "
        f"update_errors={update_errors}"
    )

    return 1 if update_errors else 0


if __name__ == "__main__":
    raise SystemExit(
        main()
    )