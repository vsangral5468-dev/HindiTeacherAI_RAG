from pathlib import Path
from ..contracts import UnsupportedFormatError
from . import pdf, docx, xlsx, csv

_ADAPTERS = {'.pdf': pdf.parse, '.docx': docx.parse, '.xlsx': xlsx.parse, '.csv': csv.parse}

def parse(path):
    suffix = Path(path).suffix.lower()
    adapter = _ADAPTERS.get(suffix)
    if adapter is None:
        if suffix in {'.doc', '.xls'}:
            raise UnsupportedFormatError(f'{suffix} is a legacy binary format and is intentionally unsupported in Phase 1. No implicit conversion is attempted.')
        raise UnsupportedFormatError(f'Unsupported format: {suffix or "[no extension]"}')
    return adapter(path)
