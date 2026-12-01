# RSI-R-3.0-Core — V22: comprobación de referencia compartida

## Estado y alcance

Primera intervención de Fase B, aislada. No equivale a la integración productiva de `real_v1`, a la superación de Fase C ni a Gate 2-Meta. Se ha trabajado sobre una copia de A.3; el manifiesto `SHA256SUMS_G2_A3.txt` de la base original se verificó íntegramente (449 entradas). Las 80 campañas históricas y las semillas reservadas permanecen intactas. No se han ejecutado campañas G2.

La enmienda V22 distingue Gate 2-Obj (no satisfecho) y Gate 2-Meta (pendiente), conserva F0-events-v3 y los techos 6.500.000.000 U/gen y 72.000.000.000 U/campaña. El código de prueba no modifica estos valores. El candidato es externo y se usa exclusivamente para comprobar infraestructura; no constituye adquisición autónoma.

## 1. Modificación de ingeniería

Se añaden dos funciones optativas al final de `rsi_r_2/productivity_assay.py`, sin alterar las funciones anteriores:

- `run_meta_productivity_assay_shared`: ejecuta dos aprendizajes objeto reales y congelados en sus ranuras meta, con un único cálculo inicial de `dev` y `val`, inyectando copias independientes de sus observaciones a cada llamada de `evolve_policy`. Retaga únicamente `policy_id`. No se comparte el estado de búsqueda de una rama con la otra.
- `real_v1_verdict`: predicado fail-closed. Requiere dos ramas completas, ninguna denegación o truncamiento de aprendizaje, evaluación puente terminada, cobertura observacional positiva de ambas ramas. Solo admite cobertura no inferior junto con ahorro estricto de U, o ganancia estricta de cobertura sin aumento de U.

La ruta diagnóstica exige bibliotecas aprendidas vacías y código objeto idéntico. Se ha excluido explícitamente la biblioteca meta porque `compose_mechanism` expande las definiciones antes de enlazar las políticas: compartir un resolutor expandido no sería necesariamente equivalente en U a ejecutarlo con `mabs_k`. Hace falta una ruta de comparación con preservación de macros para la producción. La restricción es una decisión conservadora de este diagnóstico, no una nueva limitación permanente del protocolo.

### Presupuesto

Topes por rama precomprometidos: 300.000.000 U de aprendizaje y 205.000.000 U de evaluación puente; límite conjunto de 1.200.000.000 U. Se reserva por tanto un máximo de 190.000.000 U a la evaluación compartida, para garantizar que las dos ramas puedan utilizar íntegramente sus cuotas sin competir por el saldo del ensayo. Esta asignación es una decisión adicional de ingeniería, fijada para esta prueba; no aparece literalmente como tope de referencia en V22. Si se agota, se rechaza el ensayo antes de abrir ninguna rama.

Los SubLedger cargan todos los eventos al padre. Una denegación local no marca al padre como agotado; una denegación real del padre se propaga. Se verifica la identidad de los cinco contadores lógicos, además de U. El aprendizaje interior es congelado (raíces objeto explícitas, `freeze_meta=True`, `allow_second_order=False`) y se usa `mutation_depth=2`, `meta_budget=20`, `meta_limit=24`, `max_evals=2`, `task_budget=150`, `bridge_budget=350`, `anytime_refine_budget=40`. No hay adquisiciones objeto, fixtures de segundo orden ni promoción exterior en la ruta diagnóstica.

## 2. Pruebas reales

Se han reutilizado exactamente los bancos interiores A.3 de dos tareas por partición y la semilla 60332, no semillas nuevas ni una confirmación independiente. El provisionamiento se realiza antes del Ledger; verifica disjunción de tablas completas de los seis problemas interiores y excluye las tablas de los bancos exteriores de G0 correspondientes, incluido `val_bridge` y `transfer`. La ruta de ensayo verifica tamaños, anchuras e IDs distintos. La integración productiva deberá generar y verificar bancos disjuntos de los de la generación real, no reutilizar sin más estos bancos de diagnóstico G0.

Se compara el mecanismo de referencia con un mecanismo externo que sustituye únicamente la prioridad `meta_queue` por `bound` (o `cost` si ya es `bound`), manteniendo las restantes ranuras. Las dos instantáneas de prueba son `ANCESTOR` y `F_escape/60332/G20`. No se interpretan los resultados como evidencia de que RSI haya descubierto una mejora.

| Etapa | Ancestro | Evolucionado |
|---|---:|---:|
| Referencia compartida | 189.997.045 (truncada) | 96.094.246 |
| Aprendizaje referencia | No iniciado | 176.306.013 |
| Aprendizaje candidato | No iniciado | 176.306.013 |
| Puente referencia | No iniciado | 77.422.750 |
| Puente candidato | No iniciado | 77.422.750 |
| Total U | 189.997.045 | 603.551.772 |
| Cobertura de puente por rama | No evaluable | 2/2 |
| Candidatos evaluados por rama | No iniciado | 1 |
| Ensayo completo e informativo | No | Sí |
| Promoción admisible | No | No: empate |

El coste evolucionado representa 9,2854% del techo generacional. La referencia compartida incluye 40.375.794 U de dev, 55.705.024 U de val y 13.428 U restantes de preparación. La evaluación independiente del candidato reproduce exactamente ambas observaciones con 40.375.794 y 55.705.024 U. Evitar la repetición de los dos bancos elimina 96.080.818 U de trabajo de evaluación en esa pareja; la evaluación independiente adicional de verificación fue registrada en un Ledger de diagnóstico separado y no cuenta como coste del ensayo. La comparación con los 701 M U de A.3 no aísla el ahorro causal de compartir referencia porque también se ha cambiado el mecanismo comparado y omitido adquisición objeto.

El caso ancestral demuestra que la referencia compartida puede exceder su cuota incluso antes de la metabúsqueda. Cobertura exterior positiva no garantiza por sí sola el cierre del ensayo interior. La guardia de activación en la integración debe respetar el precompromiso y reportar la causa exacta de cada ensayo no informativo.

## 3. Verificación

7/7 pruebas dirigidas de este diagnóstico: predicado estricto, rechazo de truncamiento, cobertura positiva, denegación local aislada, contabilidad/cotas y congelación meta, observaciones proyectadas, exclusión de bancos con IDs duplicados. Además se ejecutaron tres veces las dos ramas del caso evolucionado: ejecución inicial, `PYTHONHASHSEED=2` con todas las etiquetas ocultas invertidas y `PYTHONHASHSEED=1` con comprobación independiente de las evaluaciones iniciales. Los tres registros lógicos completos resultaron idénticos tras eliminar los campos temporales. La comprobación de referencia independiente también fue exacta. La suite integral de Fase C no ha sido ejecutada en esta versión.

## 4. Contratos pendientes de Fase B

1. `meta_search.py` todavía llama a `evaluate_second_order_gain` (fixtures) para `meta_only` y `joint`; hay que sustituir las rutas de promoción de V22 y su auditoría en conjunto. La estructura de `select_winner` espera `improved_slots`; los registros nuevos deben disponer de contrato explícito para no simular un resultado de fixtures.
2. `guarded_library_step` en `rsi.py` retorna inmediatamente `stitch_disabled` con `use_stitch=False`, incluyendo la adquisición meta. `stitch.py` ya expone `preserve_occurrences`, pero eso no crea ni admite `mabs_k` automáticamente. Separar adquisición de biblioteca meta de la biblioteca objeto y contrastar el mecanismo con/sin la nueva primitiva por productividad real, contabilizando descubrimiento/certificación. Mantener congeladas las ranuras y biblioteca meta en el brazo de control.
3. La composición de mecanismos del preflight inlina macros; la implementación debe conservar su código ejecutable y medir su coste real, no solo su semántica. Los dos brazos no pueden compartir observaciones cuando la representación ejecutable de las ranuras objeto o el contexto de activación difiera.
4. Fijar el tratamiento de la ranura `library`: con adquisición objeto desactivada, un candidato que cambia solo esta ranura puede ser neutral. No utilizar dicho empate como prueba de falta de expresividad ni admitirlo por un fixture. La especificación prioriza `hindsight`, `meta_queue` y `mabs_k`.
5. Integrar las opciones de configuración, bloqueo de `meta_only` y `joint`, profundidad y adquisición meta, provisión de bancos disjuntos, auditabilidad, identidad SQLite y los dos brazos. El modo histórico no debe serializar nuevos campos por defecto. Verificar paridad efectiva y ejecutar toda Fase C antes de población.

## 5. Alcance de las inferencias científicas

La separación Gate 2-Obj/Gate 2-Meta es correcta: no se reetiqueta el fallo de amortización como éxito. Pero la última rama de decisión de V22 es demasiado fuerte si interpreta cero promociones o empate en trasplante como demostración de falta de expresividad. Es necesario excluir hambre de acceso, truncamiento, ensayos no informativos, falta de sensibilidad del puente, ausencia de variedad candidata y errores de adquisición/representación. Un resultado negativo sobre un protocolo fijo acota la evidencia para ese sustrato y esas condiciones; no demuestra un límite de expresividad general.

Gate 1 conserva su resultado anterior. Gate 2-Obj permanece no satisfecho y Gate 2-Meta no evaluado. No se ha habilitado población ni Sprint 3. Esta intervención solo valida el componente aislado de referencia compartida para bibliotecas vacías.

## 6. Reproducción

El ZIP es una actualización diagnóstica, no el nuevo núcleo poblacional. Extraerlo en un directorio independiente. Contiene los módulos del núcleo necesarios para reproducir estas pruebas, la especificación, el parche respecto a A.3 y los JSON/logs. Usar la ruta al directorio A.3 completo (A.2 más su actualización A.3) como `--base`:

```bash
sha256sum -c SHA256SUMS_V22_DIAGNOSTIC.txt
python3 -B diagnostics/probe_v22_shared.py --base /ruta/A3 --snapshot ancestor --out evidence/ancestor.json
PYTHONHASHSEED=1 python3 -B diagnostics/probe_v22_shared.py --base /ruta/A3 --snapshot evolved --verify-reference --out evidence/evolved_hash1.json
PYTHONHASHSEED=2 python3 -B diagnostics/probe_v22_shared.py --base /ruta/A3 --snapshot evolved --flip-hidden --out evidence/evolved_hidden_hash2.json
python3 -B diagnostics/test_v22_shared_diagnostic.py
```

La verificación del manifiesto se hace antes de regenerar evidencias. Los JSON no incluyen telemetría temporal y se pueden comparar íntegramente; los logs de pruebas con tiempos sí pueden cambiar. El ZIP no incluye la población histórica ni un lanzador productivo G2. La única modificación del núcleo respecto a A.3 es añadir las dos funciones al módulo `productivity_assay.py`.
