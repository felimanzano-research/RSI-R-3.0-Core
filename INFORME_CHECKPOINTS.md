# RSI-R-3.0-Core — Ingeniería de persistencia intergeneracional

**Fase:** Sprint 1 (`R-2.2-F`), ampliación de infraestructura.  
**Alcance:** checkpoint entre generaciones, reanudación exacta y publicación recuperable de campaña.  
**Estado de la matriz:** 44/80 campañas; no se ha iniciado ninguna de las 36 pendientes.  
**Gate 1:** no evaluado; Sprint 2 no habilitado.  
**Unidad de trabajo:** `F0-events-v3`, sin recalibración.  
**Entorno de las pruebas nuevas:** CPython 3.13.5, SQLite 3.46.1, Linux x86_64, cuota de 4 CPU.  

## 1. Objetivo y límites del cambio

El ejecutor anterior persistía solamente campañas completas. Una interrupción durante cualquiera de las 20 generaciones destruía todo el progreso no publicado de la semilla. La modificación busca reducir la unidad de pérdida a una generación y permitir que sucesivas invocaciones, incluso en procesos distintos, continúen el mismo linaje. No es un cambio del modelo cognitivo, del protocolo de aprendizaje ni del criterio de no-inferioridad.

El entregable de partida es `RSI_R_3_0_Core_Fase_1_Sprint1_entregable.zip`. Se verificaron sus hashes antes de editar. Los 24 módulos del paquete cognitivo (todos los `rsi_r_2/*.py` que figuran en el manifiesto original), sus pruebas históricas, los presupuestos, las seis campañas nuevas ya completas, los informes históricos y las referencias a los 38 controles reutilizados se conservan. El único fichero productivo anterior modificado es `run_capped_population.py`. El gestor nuevo está fuera de `rsi_r_2`, de modo que no introduce una dependencia de persistencia en síntesis, selección, VM, gramática, comparación, Stitch, bancos o contabilidad cognitiva.

No se modifica el universo de semillas: 60332–60351 exclusivamente para la población de diagnóstico; no se tocan las de piloto ni confirmación. Las pruebas nuevas de reproducción usan semillas ya completadas, no nuevas muestras de población. Se mantienen `F_bridge` y `F_bridge_stitch` como brazos distintos; `F_dom` sigue diferido.

## 2. Auditoría de frontera y estado necesario

En el código original, `run_capped` inicializaba `ANCESTOR`, `DualLibrary`, archivo de políticas, corpus, linaje raíz, evaluaciones held/transfer iniciales y saldo acumulado. Después llamaba a `evolve_generation` en un bucle. La transición generacional retorna explícitamente la política, biblioteca dual, archivo de políticas, corpus y linaje; no se precisa mantener una pila activa de VM entre generaciones.

| Estado | Persistencia/restauración |
|---|---|
| Política activa | `Policy.record()` / `Policy.from_record()`; conserva AST y operadores meta adicionales |
| Biblioteca | `DualLibrary.record()` / `DualLibrary.from_record()`; conserva primitivas task/meta, sus usos, cuerpos, aridades, códigos y capacidades |
| Archivo evolutivo | Secuencia ordenada de registros de políticas; se restaura con `tuple(Policy.from_record(...))` |
| Corpus de desarrollo | Secuencia ordenada de AST; se convierte a tuplas recursivas con `core.tuples` |
| Linaje | `LineageEntry.record()` / `from_record()`; IDs, generación, razón de promoción, slots y primitivas |
| Historial | Fila completa de cada transición, incluyendo trazas disponibles y estados |
| Referencias iniciales | `initial_state`, `seed_held`, `seed_transfer` en cabecera |
| Presupuesto | Los cinco contadores lógicos de cada fila, `U`, límite de generación, operación denegada, `campaign_spent`, `campaign_closed` |
| Fallos bloqueantes | Se reconstruye `hard_commit_failures` contando estados `commit_failure` |
| Configuración | `RSIConfig.record()`, versión del contador, pesos y límites; comparación exacta |
| Aleatoriedad | No hay un PRNG evolutivo global mutable que deba transportarse: los usos de `random.Random` se inicializan localmente mediante semillas explícitas en generación de bancos/probes; se conserva semilla y posición generacional |
| Cachés | No se serializan VM activas ni cachés intrageneracionales. `evolve_generation` limpia `core.resolved` y los fixtures memoizados de meta al entrar con medidor activo; los bancos se regeneran determinísticamente; cachés locales pertenecen a la transición que termina |
| CPU | Se guarda la telemetría de las filas y el acumulado físico de tramos; no se pretende reproducir el tiempo físico |

Al restaurar se comprueba que la reconstrucción de `state(policy, library, archive, corpus)` y `lineage.record()` produce el mismo SHA canónico de los registros almacenados. No se actualiza ni normaliza heurísticamente el archivo o el corpus antes de la siguiente generación. Se preserva el orden exacto. Los constructores de biblioteca reconstruyen sus certificaciones al margen del medidor, y la generación siguiente conserva las llamadas originales bajo su propio `Ledger`.

## 3. Diseño: diario incremental SQLite

### 3.1 Decisión de implementación

Se comenzó por un prototipo de snapshot JSON/GZIP que escribía todo el prefijo en cada checkpoint. Sus pruebas mecánicas y dos replays de frontera fueron satisfactorios, pero su complejidad de escritura acumulada es cuadrática en el número de generaciones. El archivo histórico 60332 contiene 32.932.253 bytes JSON descomprimidos. En el replay tardío, la serialización, lectura y verificación del prefijo fueron demasiado costosas en proporción a una transición truncada. Se descartó el prototipo en favor de un diario incremental. Se conserva únicamente como antecedente en `provenance/` y sus pruebas están claramente separadas en `validation_checkpoints/prototype_snapshot/`; no es el mecanismo operativo.

El gestor final usa exclusivamente la biblioteca estándar de Python. Cada semilla dispone de `results_F_capped/<arm>/<seed>/checkpoint.sqlite3` mientras está incompleta. SQLite utiliza `journal_mode=DELETE`, `synchronous=FULL` y transacciones `BEGIN IMMEDIATE`. Es un fichero portable en reposo y evita la necesidad de un servidor SQL, servicio externo o agente Codex. La selección de SQLite, SHA-256 encadenado y JSON/GZIP por fila es una decisión de ingeniería, no un nuevo parámetro experimental.

### 3.2 Formato exacto del diario

Esquema `RSI-R-2.2-F-generation-journal-v1`:

```sql
CREATE TABLE header (payload BLOB NOT NULL, checksum TEXT NOT NULL);
CREATE TABLE generations (
    generation INTEGER PRIMARY KEY,
    payload BLOB NOT NULL,
    checksum TEXT NOT NULL
);
```

La cabecera única contiene `schema`, `identity`, `initial`. Su `payload` es JSON compactado y comprimido con GZIP (`compresslevel=3`, `mtime=0`) y `checksum=SHA256(payload)`. La identidad liga:

- Configuración completa, semilla y número total de generaciones.
- `generation_u_limit`, `campaign_u_limit`, `meter_version`, `weights`.
- Hash SHA-256 de cada módulo `rsi_r_2/*.py`, del runner, del gestor, de `U_ABSTRACT_MANIFEST.json` y del `calibration.json` congelado.
- Implementación y versión exacta de Python (tres componentes). No se liga a arquitectura, hostname ni tiempo físico. El requisito de versión es deliberadamente conservador: no se afirma equivalencia entre versiones sin validación.

Cada fila contiene `{"row": <transición completa>, "cpu_ns": <acumulado>}` comprimido. Para la generación `g`:

```text
H[-1] = SHA256(payload_header)
H[g]  = SHA256(bytes(H[g-1]) || uint64_be(g) || payload_g)
```

`generation` es clave primaria y se exige secuencia contigua 0,1,...,g. La cadena verifica bytes exactos persistidos; no constituye una firma criptográfica contra un escritor malicioso con capacidad de reescribir todo el diario. Una eliminación deliberada de filas finales puede producir un prefijo válido más corto; se repetiría trabajo, no se inventarían generaciones. La integridad de publicación final se protege adicionalmente con el digest semántico y hash del archivo, como antes.

Se guarda cabecera y primera transición en una sola transacción. En producción, cada transición posterior añade **una única fila**; el gestor permite importar un prefijo completo solamente a través de su API de diagnóstico (los replays de frontera lo utilizan). No se reescriben las filas anteriores. La lectura sí reconstruye el historial completo al abrir un nuevo tramo, por lo que su coste crece linealmente con el prefijo. La CPU de comprobaciones y serialización no forma parte del medidor cognitivo.

### 3.3 Ciclo de vida y garantías

```text
adquirir flock por semilla
  si campaña + resumen válidos: devolver cached
  si campaña sin resumen: verificar campaña, regenerar resumen, limpiar diario
  si resumen sin campaña: error explícito
  si diario existente: comprobar identidad, cadena, secuencia y presupuesto
    restaurar estado cognitivo del último commit
  si no existe commit: inicializar exactamente como antes
  para cada generación pendiente del tramo:
    ejecutar transición con Ledger original
    cerrar transición (incluye casos nulos y truncados)
    persistir una fila en transacción SQLite
  si aún faltan generaciones: devolver checkpointed:n/20
  si campaña completa:
    sellar con semantic_digest original
    publicar campaign.json.gz atómicamente
    publicar summary.json atómicamente
    retirar diario después de ambos commits
liberar flock
```

- `fcntl.flock(... LOCK_EX|LOCK_NB)` impide escritores simultáneos de una misma semilla entre instancias del runner nuevo. No protege contra el runner antiguo, por lo que no deben ejecutarse ambos sobre el mismo directorio. Un proceso muerto libera el lock del sistema operativo; el archivo `.checkpoint.lock` puede quedar y no implica un lock activo.
- Las publicaciones JSON finales usan fichero temporal en el mismo directorio, `flush`, `fsync`, `os.replace` y `fsync` del directorio. Si una publicación de resumen falla tras comprometer el archivo, la próxima invocación verifica y reconstruye el resumen. No acepta un resumen huérfano sin archivo.
- SQLite recupera una transacción no comprometida al abrir el diario. Una interrupción en medio de una generación pierde la generación en curso, no las anteriores. Una interrupción tras su commit reanuda en la siguiente. No se persiste un candidato parcialmente evaluado.
- El archivo `.sqlite3-journal` puede existir mientras hay una transacción. No eliminarlo manualmente. Para migrar, detener escritores, recuperar o copiar el conjunto de ficheros en reposo y verificar. El contenedor debe mantener sus archivos o exportarlos; el mecanismo no evita que el entorno destruya su almacenamiento.
- La garantía de durabilidad presupone un sistema de archivos local POSIX y almacenamiento que respete `fsync` y las garantías de SQLite. No se ha certificado NFS, cortes eléctricos ni drivers específicos. SHA no sustituye backups. No editar fuentes durante una campaña.

## 4. Cambios del runner y validación de invariantes

`run_capped(cfg, gen_limit, cam_limit, *, checkpoint=None, max_generations=None, seal_partial=True)` conserva su uso histórico sin checkpoint. La rama de restauración obtiene prefijo, verifica aritmética/linaje y reconstruye estado; la rama inicial no cambia su mecanismo de preparación. El bucle comienza en `len(rows)` y termina en `min(cfg.generations, len(rows)+max_generations)` si hay tramo. La configuración total continúa siendo 20 generaciones: el tramo no convierte la campaña en una configuración diferente ni altera la generación de tareas.

La sección interna desde cálculo de saldo y creación de `Ledger` hasta la construcción de `row` conserva el código original. Se añade `checkpoint.save(snapshot(seal=False))` después de `rows.append(row)`. Los checkpoints ya verifican integridad de bytes y por ello, al reanudar, el verificador estructural no vuelve a calcular un digest de campaña completa que no existe todavía. La API puede sellar un prefijo de diagnóstico; la CLI productiva evita hacerlo para ahorrar CPU. En el resultado final se conserva `semantic_digest` y el esquema `RSI-R-2.2-F-capped-v1` originales. Los consumidores originales de resultados no necesitan cambios. `verify_campaign` por defecto exige todas las generaciones y verifica el digest; su modo parcial exige invocación explícita. Los verificadores no se ejecutan bajo Python optimizado (`-O`), prohibido en el runner. Se exige ausencia de un `Ledger` externo al entrar.

Se endurecen las comprobaciones estructurales (no el criterio cognitivo):

- Cadena de estados y linaje, índice y vínculo padre/hijo exactos.
- Identidad aritmética `U = 576*vm_steps + 373*obs_ops + 635*qf_lia_ops` para cada fila; enteros no negativos para los cinco contadores y U.
- Límite efectivo exacto `0` si ya cerrada, o `min(6.500.000.000, 72.000.000.000 - U_acumulada)` en producción; conservación del cierre al agotar campaña.
- Los casos nulos no contienen registros cognitivos inventados y preservan el estado; los casos comprometidos conservan coincidencia de estado, linaje, `record.learning_cost` y contadores de fila.
- Fallos de commit y operaciones denegadas permanecen explícitos. No se resetea el contador de campaña al cambiar de proceso.
- Se conserva el formato y cálculo de resumen original. Se rechazan trabajos duplicados. Al adjuntar controles históricos, se fusionan referencias ya existentes en vez de borrarlas al solicitar un subconjunto. No lanzar dos actualizaciones simultáneas del manifiesto global de reutilización; en la reanudación F no es necesario actualizarlo.

### Nuevos ficheros y modificaciones

| Fichero | Función |
|---|---|
| `checkpoint_manager.py` | Diario SQLite, identidad, encadenado, publicación atómica, bloqueo y recuperación |
| `run_capped_population.py` | Único fuente anterior modificado; restauración, corte, verificación, finalización recuperable |
| `diagnostics/test_checkpoints.py` | Pruebas mecánicas, procesos independientes, corrupción, rollback tras SIGKILL, recuperación final |
| `diagnostics/test_checkpoint_library.py` | Restauración de biblioteca con primitivas objeto y meta, política enlazada, archivo/corpus ordenados |
| `diagnostics/replay_checkpoints.py` | Reproducción de una transición real desde prefijo histórico, verificación lógica estricta |
| `diagnostics/replay_full_campaign.py` | Reproducción completa con invocaciones separadas y cambio de PYTHONHASHSEED |
| `diagnostics/benchmark_checkpoint_io.py` | Medición de escritura/lectura sin aprendizaje, con registros reales |
| `diagnostics/checkpoint_status.py` | Inspección operativa de la matriz de diarios y archivos, sin proclamar validez científica |
| `diagnostics/verify_checkpoint_release.py` | Verificación de hashes históricos incluyendo el runner previo conservado |
| `README_CHECKPOINTS.md` | Instrucciones de instalación, operación, reanudación y migración |
| `provenance/DIFF_CHECKPOINT_RUNNER.patch` | Diff exacto del ejecutor anterior al actual |

El gestor tiene 214 líneas físicas y el ejecutor final 216 líneas; el ejecutor original se conserva completo en `provenance/run_capped_population_pre_checkpoint.py`. Los ficheros en `provenance` son históricos, no importados por producción. Los logs de intentos fallidos no se borran.

## 5. Métricas: qué preservamos y qué no

| Métrica | Tratamiento |
|---|---|
| `vm_steps`, `obs_ops`, `qf_lia_ops`, `obj_exp`, `meta_exp` | Se preservan exactamente en las generaciones comprometidas; no se cobran de nuevo al restaurar |
| `U` por fila, `learning_U` acumulado, techos y cierre | Se reconstruyen de filas comprometidas y se verifican antes de continuar |
| Promociones, políticas, corpus, bibliotecas y trayectoria | Se comparan estructuralmente y mediante hash canónico |
| Held / transferencia, `transfer_U`, candidatos del puente | Se mantienen los bancos, funciones de evaluación y registros originales |
| `cpu_ns`, tiempos del scheduler, provisión y RSS | Telemetría física; puede variar por hardware, reanudación, caché y fragmentación |
| Trabajo físicamente perdido antes del commit | No se incorpora al linaje experimental; debe contabilizarse aparte si se evalúa eficiencia operacional real |

Las operaciones de persistencia se ejecutan fuera del `scope(Ledger)` cognitivo. El contador total `cpu_ns` suma los tramos comprometidos excluyendo CPU medida del gestor de I/O, pero incluye parte de la restauración, verificación y provisión; no equivale estrictamente al reloj de una corrida continua. El campo no registra trabajo de una generación abortada por interrupción de proceso. No se utiliza para Gate 1. El `semantic_digest` antiguo se conserva y excluye telemetría y `learning_cost` anidado por compatibilidad. Para las pruebas de equivalencia se usa además una proyección lógica **más fuerte** (`logical`): elimina únicamente las claves de digest y tiempo/RSS (`cpu_ns`, `scheduler_cpu_ns`, `rss_mb`, `measured_learning_cpu_ns`, `provisioning_cpu_ns`, `learning_cpu_ns`, `provision_cpu_ns`) y conserva `learning_cost` y sus contadores no temporales. Se compara SHA sobre JSON canónico, no el archivo GZIP físico byte a byte (contiene telemetría distinta).

El presupuesto lógico experimental queda intacto, no se garantiza que el tiempo de ejecución sea idéntico. La evidencia de equivalencia se refiere al software y configuraciones probadas, no constituye una demostración universal para futuras versiones o arquitecturas.

## 6. Pruebas ejecutadas en esta edición

### 6.1 Integridad y regresión

| Prueba | Resultado | Evidencia |
|---|---:|---|
| Manifiesto histórico completo | 148/148 | `validation_checkpoints/historical_integrity_final.log` |
| Manifiesto histórico de fuentes | 64/64 | mismo log |
| F.0 | 8/8 | `validation_checkpoints/test_F0_final.log` |
| F.1–F.3 | 11/11 | `validation_checkpoints/test_F1_final.log` |
| Checkpoints | 5/5 | `validation_checkpoints/mechanical.log` |
| Restauración de primitivas objeto/meta | 1/1 | `validation_checkpoints/library.log` |

La regresión histórica 122/122 sigue documentada en `logs/regression_final.log`, ejecutada en el Sprint 1 previo; no se ha vuelto a ejecutar la suite completa en esta intervención. Sus fuentes y el núcleo que prueba son idénticos según hashes. Las pruebas nuevas de persistencia y las suites F.0/F.1 sí fueron ejecutadas después de las modificaciones finales del runner.

Las cinco pruebas específicas cubren: fallo inyectado antes de publicar con preservación del archivo anterior y bloqueo concurrente; archivo final huérfano reconstruido exactamente y caso `cached`; comparación de tres transiciones con registros cognitivos completos en configuración reducida; SIGKILL de proceso con una transacción SQLite abierta seguida de recuperación del último commit; campaña reducida de cuatro generaciones (incluidas transiciones nulas por cuota) reanudada en procesos Python distintos con distintos `PYTHONHASHSEED`, comprobación del digest y de todos los campos lógicos, rechazo de identidad incompatible y corrupción de la cadena, rechazo de un saldo incoherente aun recalculando el checksum y rechazo de fichero no SQLite. Las pruebas usan directorios temporales, no la población.

El fixture de biblioteca usa una `abs_0` objeto con semántica mux, una `mabs_0` meta con función hinge, políticas con operadores adicionales y un corpus de AST que referencia la primitiva. Comprueba igualdad de objetos restaurados, SHA canónico, orden, linaje y auditoría de la biblioteca. No es una campaña `F_bridge_stitch` poblacional, y no demuestra una promoción real de Stitch bajo el protocolo completo.

Se conservaron los errores de dos pruebas iniciales durante la edición de los diagnósticos (una sustitución incorrecta del cuerpo de la prueba de corrupción y un fixture que construía una política con operador meta sin pasar `extra_ops`). Se corrigieron los **tests**, no se modificó el núcleo para forzar su resultado; los logs finales son los indicados arriba. El prototipo de snapshot completo también conserva sus logs históricos separados, pero no se toma como resultado de la arquitectura final.

### 6.2 Replays de frontera real con el diario final

Índices `generation` internos base cero. Se importa un prefijo histórico ya verificado a un diario temporal, se carga y reejecuta exactamente una transición, con la configuración completa de 20 generaciones y cuotas originales. Se compara la fila con el registro histórico usando la proyección fuerte y todos los contadores lógicos.

| Semilla, generación | Estado | vm_steps | obs_ops | qf_lia_ops | obj_exp | meta_exp | U |
|---|---|---:|---:|---:|---:|---:|---:|
| 60335, g=1 (G2) | completed | 66.135 | 3.671.934 | 268.262 | 2.402 | 447 | 1.578.071.512 |
| 60332, g=19 (G20) | truncated_before_commit | 18.436 | 1.601.108 | 143.552 | 1.018 | 173 | 698.987.940 |

En ambos casos los valores reejecutados coinciden exactamente con los originales. Hash fuerte de fila 60335: `96a34a648946d5e64d29cb44a8f7e501466961ba6d7cea975b8dd223daaf4728`; 60332: `807485d618019eab4a808d50b2823540e3aa90fbec3d6b736cfd1952d8d794fb`. El replay tardío reproduce también el digest final de campaña, sin ocultar el truncamiento. Evidencia completa: `validation_checkpoints/F_bridge_60335_g1.json` y `F_bridge_60332_g19.json`.

### 6.3 Replays completos desde cero con reinicios reales

Se han reejecutado **dos campañas reales completas (40 transiciones)** desde `ANCESTOR`, con la configuración de producción original, sin utilizar prefijos históricos en estos replays. Se hicieron cuatro invocaciones CLI independientes por semilla, cinco generaciones por invocación; cada nueva invocación empleó otro `PYTHONHASHSEED` (1, 2, 3, 4). Ambas campañas publicaron su archivo y resumen definitivos y se verificó la identidad de todos los campos lógicos de las 40 filas y de la campaña completa, incluido el `learning_cost` anidado salvo telemetría.

| Semilla | Transiciones idénticas | U original = U replay | Digest final igual | SHA fuerte igual | Reloj total replay (s) |
|---|---:|---:|---|---|---:|
| 60332 | 20/20 | 71.922.318.297 | Sí | Sí | 181.331 |
| 60335 | 20/20 | 69.885.834.610 | Sí | Sí | 200.321 |

Digests semánticos finales y hashes de la proyección fuerte:

- 60332: digest `a59134704537989968aff23f2c761c25d870091f4857af84807eda3463d3edc0`; SHA fuerte `ccee55740907caba6266239772a43c679d94c24087bfa0b8c311bfc94788ba59`.
- 60335: digest `1b3645708d540803e589ac708ea4ff5e6604bc09f7c120605ffb78b54e30dd3d`; SHA fuerte `e6fc56d59ea643979d64412069e4143be0a3b629235ae780a0b182e2b8c804d6`.

Los dos procesos de validación terminaron con código 0. Se conservan los informes `validation_checkpoints/full_60332.json` y `full_60335.json`, sus logs y los archivos GZIP y resúmenes reproducidos en `validation_checkpoints/full_replays/`, físicamente separados de la matriz. Los SHA de los archivos GZIP originales y reejecutados son diferentes, como es esperable por la telemetría física; no hay divergencias de estado, decisión, transferencia ni U. Los tiempos de reloj son observaciones de ejecuciones concurrentes con otras validaciones y no sirven como comparación controlada de velocidad. No son dos semillas nuevas ni dos campañas adicionales para el análisis.


### 6.4 Coste de persistencia medido

`diagnostics/benchmark_checkpoint_io.py 60332` no ejecuta aprendizaje. Reutiliza las 20 filas reales de la campaña histórica para medir la escritura incremental, y verifica que el diario reconstruye el mismo digest. El resultado `validation_checkpoints/io_60332.json` contiene las 20 mediciones individuales.

| Medida | Valor |
|---|---:|
| CPU de las 20 escrituras | 0,479102455 s |
| Reloj agregado de las 20 escrituras | 0,523257753 s |
| CPU máxima de una escritura | 0,040219166 s |
| CPU de carga íntegra (incluye cadena y descompresión, excluye comparación final) | 1,236327511 s |
| Reloj de carga íntegra | 1,237797647 s |
| Tamaño final SQLite | 2.129.920 bytes |
| Tamaño histórico GZIP | 2.094.507 bytes |
| CPU histórica de la campaña | 218,012784085 s |

La suma de escrituras equivale al 0,22 % de la CPU histórica de esa campaña; esta razón es orientativa, no una medición pareada del sobrecoste global, porque excluye la carga de cada reinicio y la comparación final y se divide por una campaña previa. No se afirma que cualquier frecuencia de corte tenga sobrecoste total <1 %. Escribir una fila es independiente de la longitud del prefijo (salvo operaciones pequeñas de índice y cabecera); recuperar y verificar un prefijo cuesta proporcionalmente a su longitud. Un corte cada generación implica más restauraciones que un corte cada cinco. Se ha privilegiado resiliencia sin obligar a reiniciar después de cada commit.

## 7. Estado de Sprint 1 tras la ingeniería

| Brazo | Reutilizadas | Nuevas completas | Total | Pendientes |
|---|---:|---:|---:|---:|
| A_capped | 20 | 0 | 20 | 0 |
| H_capped | 18 | 2 | 20 | 0 |
| F_bridge | 0 | 4 | 4 | 16 |
| F_bridge_stitch | 0 | 0 | 0 | 20 |
| Total | 38 | 6 | 44 | 36 |

Se verificó con `--plan-only` que el siguiente lote enumera exactamente `F_bridge/60336–60351` y nada de Stitch. Las campañas de validación son duplicados de semillas ya completas, excluidos de `results_F_capped`; no aumentan el denominador ni se usan para un resultado más favorable. No se ha iniciado ninguna nueva semilla pendiente. No se ha modificado `analysis_F/status.json` ni se proclama Gate 1. Las campañas antiguas siguen siendo reutilizables con sus hashes. Los grandes datos de los 38 controles AH se mantienen en el ZIP anterior `RSI_R_3_0_Core_Fase_1_AH_20x20_COMPLETO.zip`; este paquete incluye sus referencias, no duplica ese archivo de datos. Para cerrar la matriz y auditar los controles hará falta ese archivo anterior. Todos los fuentes del ejecutor, módulos y pruebas están incluidos aquí.

## 8. Operación siguiente y criterios de no contaminación

Para la primera etapa, ejecutar desde la raíz de la edición:

```bash
python3 -B run_capped_population.py --out results_F_capped \
  --variants F_bridge --seeds $(seq 60336 60351) \
  --allow-partial-development --workers 4
```

Si la sesión tiene ventanas cortas, repetir por bloques de hasta cuatro semillas y por tramos de una o varias generaciones:

```bash
python3 -B run_capped_population.py --out results_F_capped \
  --variants F_bridge --seeds 60336 60337 60338 60339 \
  --allow-partial-development --workers 4 --max-generations-per-job 1
python3 -B diagnostics/checkpoint_status.py --input results_F_capped
```

`--max-generations-per-job` limita la cantidad de generaciones nuevas por trabajo, no modifica `cfg.generations=20`, ni establece un límite de segundos. Si una generación es más larga que la ventana y se mata sistemáticamente antes de su commit, no progresará: la alternativa sería una infraestructura con ventana mayor o la futura ingeniería intrageneracional. No se implementa esto último ahora porque exige serializar estado de buscador, transacciones cognitivas activas y eventualmente pilas de ejecución, aumentando el riesgo de modificar semántica. El límite de pérdidas es una generación no comprometida por semilla/worker, no una instrucción.

Después de completar las 20 semillas de F_bridge, agregar G20 y revisar `val_bridge` (rechazos, coste y clases de promoción), comparar con A_capped. Los umbrales solicitados permanecen 83/120 resueltas y `transfer_U ≤ 11.239.388.593 U`, 0 regresiones por compresión y 0 fallos de cierre. No convertir un rechazo escaso del puente en afirmación causal: el brazo combina Pareto y puente. Si no alcanza el criterio y se reproduce la inversión de escala, detener antes de Stitch; si lo supera, ejecutar las 20 de `F_bridge_stitch`, verificar sus guardias y efectuar la auditoría fría de 3 semillas conforme al protocolo. No usar confirmatorias durante la ingeniería. Sólo después de la matriz y auditoría se decide formalmente Gate 1 y Sprint 2.

## 9. Limitaciones y conclusiones de ingeniería

- La garantía se refiere a fronteras comprometidas, no al interior de una generación. No persiste una VM, enumerador, candidato o `Ledger` abierto. Se conserva la posibilidad de reproducir el trabajo abortado sin contaminar las métricas, pero se pierde su CPU física.
- No se ha demostrado migración entre sistemas operativos o versiones de Python. Se requiere local POSIX y versión exacta del intérprete para una reanudación. Los datos se pueden transportar en reposo, con hashes e identidad; no se afirma una equivalencia universal de hardware/ABI.
- La prueba de biblioteca es un fixture y las campañas completas de validación son del brazo sin Stitch. El futuro brazo Stitch sigue sujeto a las pruebas originales y auditoría fría; no se anticipan sus resultados.
- `CheckpointManager` no aporta autonomía cognitiva adicional; es infraestructura de observación y persistencia. Puede utilizarse como base para bifurcaciones o trasplantes en fases posteriores, pero ese diseño no se ha implementado aquí.
- No se ha cambiado el conjunto de hipótesis, ni los presupuestos, ni se ha rebajado el objetivo de Sprint 1. No se evalúa RSI recursiva ni productividad de segundo orden en este trabajo.

La siguiente decisión operativa es reanudar el lote de 16 semillas F_bridge con el ejecutor nuevo. El Sprint 1 sigue abierto. La infraestructura permite avances acumulativos de una generación a otra sin depender de un proceso largo indivisible.
