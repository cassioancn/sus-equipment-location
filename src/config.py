"""Central configuration for the SUS Optimal Equipment Location project."""

from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
DATA_RAW = DATA_DIR / "raw"
DATA_SILVER = DATA_DIR / "silver"
DATA_GOLD = DATA_DIR / "gold"
DUCKDB_PATH = DATA_DIR / "sus.duckdb"

# Ensure directories exist
for _d in (DATA_RAW, DATA_SILVER, DATA_GOLD):
    _d.mkdir(parents=True, exist_ok=True)


UF_CODES: dict[str, str] = {
    "RO": "11", "AC": "12", "AM": "13", "RR": "14", "PA": "15", "AP": "16", "TO": "17",
    "MA": "21", "PI": "22", "CE": "23", "RN": "24", "PB": "25", "PE": "26", "AL": "27",
    "SE": "28", "BA": "29", "MG": "31", "ES": "32", "RJ": "33", "SP": "35", "PR": "41",
    "SC": "42", "RS": "43", "MS": "50", "MT": "51", "GO": "52", "DF": "53",
}


@dataclass(frozen=True)
class EquipmentProfile:
    """Metadata and DATASUS filter codes for a high-complexity equipment type."""

    key: str
    display_name: str
    cnes_codequips: tuple[str, ...]  # Supports legacy + Portaria SAES/MS 3.695/2026 split codes
    cnes_tipequip: str | None
    sia_proc_prefix: str
    sia_file_prefix: str  # "PA" for Produção Ambulatorial, "AN" for APAC Nefrologia
    default_radius_km: float
    default_radius_min: float
    min_hospital_types: tuple[str, ...]  # CNES TP_UNID eligible for hospital/imaging infra


EQUIPMENT_PROFILES: dict[str, EquipmentProfile] = {
    "tomografo": EquipmentProfile(
        key="tomografo",
        display_name="Tomógrafo Computadorizado",
        # Portaria SAES/MS nº 3.695/2026 desagregou CODEQUIP 11 em 26..30 por nº de canais:
        # 11=Genérico/legado, 26=4 canais, 27=16 canais, 28=32 canais, 29=64 canais, 30=128 canais
        # (Exclui 31=Simulador para Radioterapia de uso exclusivo)
        cnes_codequips=("11", "26", "27", "28", "29", "30"),
        cnes_tipequip="01",  # Oficial DATASUS CNES: 01 = Diagnóstico por Imagem
        sia_proc_prefix="0206",  # SIGTAP Grupo 02, Subgrupo 06 (Tomografia Computadorizada)
        sia_file_prefix="PA",
        default_radius_km=60.0,
        default_radius_min=60.0,
        # 05=Hospital Geral, 07=Hospital Especializado, 36=Clínica/Centro Especialidade,
        # 39=Unidade de Apoio Diagnose e Terapia (SADT), 62=Hospital Dia, 73=Pronto Atendimento
        min_hospital_types=("05", "07", "36", "39", "62", "73"),
    ),
    "ressonancia": EquipmentProfile(
        key="ressonancia",
        display_name="Ressonância Magnética",
        # 12=Legado + 32..35 subcódigos de campo magnético da Portaria SAES/MS 3.695/2026
        cnes_codequips=("12", "32", "33", "34", "35"),
        cnes_tipequip="01",
        sia_proc_prefix="0207",  # SIGTAP Grupo 02, Subgrupo 07 (Ressonância Magnética)
        sia_file_prefix="PA",
        default_radius_km=80.0,
        default_radius_min=75.0,
        min_hospital_types=("05", "07", "36", "39", "62"),
    ),
    "hemodialise": EquipmentProfile(
        key="hemodialise",
        display_name="Equipamento de Hemodiálise",
        cnes_codequips=("54", "77"),
        cnes_tipequip=None,
        sia_proc_prefix="030501",  # SIGTAP Tratamento em Nefrologia / Hemodiálise
        sia_file_prefix="PA",
        default_radius_km=50.0,
        default_radius_min=50.0,
        min_hospital_types=("05", "07", "36", "39", "62"),
    ),
}

DEFAULT_UF = "RS"
DEFAULT_EQUIPMENT = "tomografo"

# DATASUS FTP configuration
DATASUS_FTP_HOST = "ftp.datasus.gov.br"
DATASUS_CNES_EQ_DIR = "/dissemin/publicos/CNES/200508_/Dados/EQ"
DATASUS_CNES_ST_DIR = "/dissemin/publicos/CNES/200508_/Dados/ST"
DATASUS_SIA_PA_DIR = "/dissemin/publicos/SIASUS/200801_/Dados"

# OSRM Public Table API
OSRM_BASE_URL = "https://router.project-osrm.org"
OSRM_BATCH_SIZE = 50
CIRCUITY_FACTOR_FALLBACK = 1.30  # Fallback road/geodesic ratio if OSRM has no route
AVG_FALLBACK_SPEED_KMH = 65.0
