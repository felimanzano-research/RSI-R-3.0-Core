# Sprint 2 — preflight reproducible, NO lanzamiento poblacional

Leer primero `INFORME_G2_PREFLIGHT.md`. Esta entrega es una copia extendida del ZIP final F_escape; conserva los resultados históricos y contiene tres módulos experimentales nuevos. No existe aún una configuración G2 poblacional válida. No ejecutar el lanzador histórico de F_escape para intentar correr G2. Los logs históricos acreditan únicamente la versión histórica.

```bash
sha256sum -c SHA256SUMS_G2_PREFLIGHT.txt
python3 -B diagnostics/test_G2_memory.py
python3 -B diagnostics/test_G2_assay.py
python3 -B diagnostics/run_G2_memory_preflight.py
python3 -B diagnostics/transplant_preflight.py
python3 -B diagnostics/verify_G2_off.py F_bridge
python3 -B diagnostics/verify_G2_off.py F_escape
python3 -B diagnostics/test_F0.py
python3 -B diagnostics/test_F1_fast.py
python3 -B diagnostics/test_checkpoints.py
```

Los scripts diagnósticos escriben únicamente sus archivos en `logs/G2_preflight/`; después de reejecutarlos, el manifiesto original de entrega deja de ser un manifiesto de esos logs regenerados. Se aconseja comprobar la integridad antes de reproducir y trabajar en una copia. Las cuotas del preflight no son cuotas precomprometidas de población. No se han ejecutado semillas reservadas. Para auditoría completa de los controles A/H históricos referenciados se necesita, como en la base, el ZIP AH anterior.
