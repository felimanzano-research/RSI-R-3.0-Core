# RSI-R-3.0-Core — F_escape (heuristic_v1)

## Estado y uso

Consultar `INFORME_F_ESCAPE.md` y `logs/escape_validation/` para el estado real de pruebas y población. El hecho de contener el código no autoriza a interpretar Gate 1 como superado.

Base congelada: `RSI_R_3_0_Core_Sprint1_F_bridge_COMPLETO.zip`, SHA-256 `b790c71a04126eb752d1b791081a2061542d1353e971b89df639f8eb4579eeb1`. La especificación, revisión previa y JSON contrafactual se conservan en `provenance/F_escape/`. Las campañas históricas y referencias reutilizadas siguen en `results_F_capped/`; las de la nueva variante, exclusivamente en `results_F_escape/`. El ZIP original no se modificó. Los manifiestos históricos son evidencia de versiones antiguas; no se espera que los hashes de los siete fuentes modificados coincidan con ellos. El manifiesto de esta entrega permite verificar el conjunto actual.

## Reproducción

Desde el directorio raíz de esta entrega, con Python 3, sin `-O` ni bibliotecas externas nuevas:

```bash
# Verificar el paquete actual (no el manifiesto de una versión anterior).
sha256sum -c SHA256SUMS_F_ESCAPE.txt
# Verificar el DAG contra el ZIP original (suministrarlo como argumento si está en otra ruta).
python3 -B diagnostics/verify_escape_dag.py /ruta/RSI_R_3_0_Core_Sprint1_F_bridge_COMPLETO.zip
# Regresión íntegra en una sesión: 122 + 8 + 11 + 5 + 10.
bash diagnostics/validate_F_escape.sh
# Solo cuando todas las pruebas están verdes y el manifiesto de fuentes coincide:
bash diagnostics/launch_F_escape.sh
# O ejecutar por cortes intergeneracionales; repetir el mismo comando hasta completar.
bash diagnostics/launch_F_escape.sh --max-generations-per-job 4
python3 -B diagnostics/analyze_F_escape.py
```

El lanzador comprueba que las cinco suites se ejecutaron íntegramente (conteos y códigos de salida), que el DAG interno no cambió y que el hash de fuentes coincide. No repite campañas publicadas; los diarios SQLite permiten reanudar las pendientes. No se admiten semillas fuera de `60332–60351`. Los comandos no activan `F_dom`, Stitch, ni Sprint 2. Las campañas de validación son aisladas y nunca se agregan a la población.

La variante `F_escape` fija `slots_e1`, `batch`, `pareto_u`, `val_bridge`, `transactional`, `use_stitch=False`, `escape_mode='heuristic_v1'`, 20 generaciones, `meta_limit=24`, `meta_budget=400`, `max_evals=8`, y los techos 6.500.000.000 / 72.000.000.000 U. Se mantiene la tarifa lógica `F0-events-v3` de `(576,373,635)`.

`escape_mode='off'` omite ambos campos nuevos del estado y la configuración histórica. No se cambia el formato lógico de `F_bridge`. No obstante, la identidad de un diario también incluye el hash de los fuentes: un **diario activo** de una versión anterior no debe abrirse con esta versión nueva. Los 20 F_bridge ya estaban publicados y no existía ningún diario activo de ellos. El nuevo gestor bloquea la reanudación cruzada entre variantes.

## Auditoría

`diagnostics/analyze_F_escape.py` lee solamente pares finales `summary.json` + `campaign.json.gz`, verifica los digests y los contadores, y no incluye prefijos parciales en agregados G20. En caso de superar los cinco criterios cuantitativos, el JSON indica tres semillas para auditoría fría: primera y última con promoción de escape en orden de semilla y una tercera próxima al centro del intervalo que no coincida con ellas. Si no existen dos semillas con promoción de escape, la auditoría precomprometida no puede considerarse cumplida.

```bash
python3 -B diagnostics/audit_capped.py results_F_escape/F_escape/<semilla>/campaign.json.gz
```

No se debe abrir Sprint 2 si falla algún requisito cuantitativo o la auditoría. La evaluación del brazo con Stitch permanece como decisión explícita separada, no como una ejecución automática.

Los 38 controles históricos reutilizados están referenciados y no se duplican en el ZIP; para auditoría independiente de su contenido completo se requiere el entregable previo `RSI_R_3_0_Core_Fase_1_AH_20x20_COMPLETO.zip`. Los 22 archivos de campaña ya publicados (20 F_bridge y 2 H_capped recalculados) se incluyen intactos.
