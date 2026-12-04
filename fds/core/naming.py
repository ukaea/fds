def normalise_facility_name(name: str | None) -> str | None:
    """Case-fold a facility name; ``None`` passes through.

    Facility names are stored lower-cased so that a facility registered as "MAST"
    resolves through ``/facilities/mast`` and vice versa. Apply this to every
    externally supplied facility name, on both write and lookup paths; use
    ``title`` for the canonical display form.
    """
    return name.lower() if name is not None else None
