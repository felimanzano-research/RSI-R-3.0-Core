#!/usr/bin/env python3
import json,csv,statistics,math,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
status=json.loads((ROOT/'analysis_AH/status.json').read_text()); ag=status['aggregates'];a,h=[ag[v] for v in ['A_R21_no_stitch','H_E1_no_stitch']]
seeds=list(csv.DictReader((ROOT/'analysis_AH/seed_costs.csv').open()));pairs=list(csv.DictReader((ROOT/'analysis_AH/paired.csv').open())) if status['matched_seeds'] else []
full=status['completed_campaigns']==40;lines=[]
def add(s=''):lines.append(s)
def fmt(v):return f'{v:,}'.replace(',','.')
def table(keys,headers):
 add('| '+ ' | '.join(headers)+' |');add('|'+ '|'.join('---' for _ in headers)+'|')
 for row in keys:add('| '+' | '.join(map(str,row))+' |')
add('# RSI-R-3.0-Core — Fase 1 / F.0-AH: revalidación instrumentada de controles')
add(f'\n**Estado:** {"COMPLETA" if full else "PARCIAL"}. {status["completed_campaigns"]}/40 campañas; {status["completed_generations"]}/800 generaciones. Semillas diagnósticas 60332–60351, 20 generaciones por semilla. No se ha utilizado ninguna semilla confirmatoria ni del piloto.')
add('\n## 1. Objetivo y alcance\n')
add('Medir A (`A_R21_no_stitch`) y H (`H_E1_no_stitch`) con la unidad lógica F.0 congelada, manteniendo el criterio de promoción histórico. Esta es una revalidación de referencias; **no** es la ejecución de F_bridge, F_dom o F_both. Se ejecuta sin límite adicional de U, con los presupuestos locales y de seguridad históricos. Una comparación a igualdad de presupuesto integral requerirá una política de asignación fijada antes de ejecutar F, y controles adecuadamente presupuestados. El aprendiz no consulta las etiquetas ocultas. Los bancos held/transfer son diagnósticos históricos, no las reservas finales de confirmación.')
add('\n## 2. Integridad, configuración y método\n')
add('Se extrajo F.0 del ZIP original y se verificó su SHA256SUMS.txt. Los 80 archivos históricos A/H (JSON comprimido y resumen por semilla) se cotejaron con el manifiesto de Fase 0. Las ocho pruebas de contabilidad F.0 pasaron de nuevo. El código y los pesos de F.0 permanecen congelados: F0-events-v3, U = 576·vm_steps + 373·obs_ops + 635·qf_lia_ops. El SHA-256 de la calibración es 11bab7db79e173c4080c45bdc368faf06501591aaf51ebdfa75671c2d6eb2403. Python 3.13.5, AMD EPYC 9V74, límite cgroup de 4 CPU y 4 GiB; ejecución con cuatro trabajadores, y dos A pausados temporalmente mientras se ejecutaban las dos primeras H, luego reanudados. No se cambia el código ni la configuración de los trabajos al alterar su orden.')
add('El ejecutor comprueba por campaña la configuración histórica, recalcula el digest de linaje, compara cada registro generacional después de excluir exclusivamente la telemetría y los tiempos, y registra el digest de los costes por separado. El resumen adicional comprueba hashes de archivo, fórmulas de U, digest de contadores y las 20 generaciones por campaña. Se incluye un segundo verificador frío desde JSON (`report_AH_metered.py`); no se confunde su disponibilidad con su ejecución íntegra. No se han realizado nuevas auditorías semánticas integrales en este paso.')
add('\n## 3. Estado de ejecución\n')
table([['A',a['completed'],a['generations'],a['parity']],['H',h['completed'],h['generations'],h['parity']],['Total',status['completed_campaigns'],status['completed_generations'],status['parity']]],['Brazo','Campañas (objetivo 20/20)','Generaciones (objetivo 400 por brazo)','Paridad generacional'])
if not full:
 add('\n**Pendientes** (no son resultados válidos): '+', '.join(f"{v}: "+', '.join(str(x['seed']) for x in status['missing'] if x['variant']==v) for v in ["A_R21_no_stitch","H_E1_no_stitch"] if any(x['variant']==v for x in status['missing']))+'. No se cuentan archivos temporales ni campañas interrumpidas; el ejecutor reanudable repite desde la semilla las que no han llegado a completarse.')
add('\n## 4. Totales de las campañas completas\n')
add('**Los totales de A y H no se comparan directamente si sus tamaños muestrales difieren.** La comparación pareada se encuentra en el apartado siguiente.')
metrics=[('Tareas held resueltas G20','held_solved_G20'),('Tareas transfer resueltas G20','transfer_solved_G20'),('Expansiones held G20','held_expansions_G20'),('Expansiones transfer G20','transfer_expansions_G20'),('Expansiones objeto de aprendizaje','learning_obj_exp'),('Expansiones meta de aprendizaje','learning_meta_exp'),('Pasos VM aprendizaje','learning_vm_steps'),('Operaciones observacionales aprendizaje','learning_obs_ops'),('Operaciones QF_LIA aprendizaje','learning_qf_lia_ops'),('U aprendizaje, 20 generaciones','learning_U'),('U held, G20','held_U_G20'),('U transfer, G20','transfer_U_G20'),('U held, todas las generaciones','held_U_all20'),('U transfer, todas las generaciones','transfer_U_all20'),('Mediana U aprendizaje/generación','U_gen_median'),('P90 U aprendizaje/generación','U_gen_p90'),('Máximo U aprendizaje/generación','U_gen_max')]
table([[label,fmt(a[k]) if k in a else '—',fmt(h[k]) if k in h else '—'] for label,k in metrics]+[['CPU campañas (s)',f"{a.get('campaign_cpu_ns',0)/1e9:.2f}",f"{h.get('campaign_cpu_ns',0)/1e9:.2f}"],['CPU aprendizaje medido (s)',f"{a.get('learning_cpu_ns',0)/1e9:.2f}",f"{h.get('learning_cpu_ns',0)/1e9:.2f}"],['U/CPU aprendizaje (ns)',f"{a.get('learning_U_to_measured_cpu_ns',0):.4f}",f"{h.get('learning_U_to_measured_cpu_ns',0):.4f}"]],['Indicador','A','H'])
add('\nEl coste lógico de evaluación científica se contabiliza aparte del coste del aprendiz. Los agregados de held/transfer de las 20 generaciones no incluyen la evaluación del ancestro G0. El CPU total de campaña incluye preparación/evaluaciones internas al runner, pero no la comprobación histórica y la compresión posterior a `run_campaign`. RSS es pico de proceso, no memoria incremental por generación; puede reflejar campañas previas ejecutadas por el mismo trabajador.')
add('\n## 5. Contrastes por semilla emparejada\n')
add(f'Semillas presentes en ambos brazos: **{len(pairs)}/20**. Los contrastes son diagnósticos, no inferencia confirmatoria.')
keys=['learning_U','learning_cpu_ns','held_U_G20','transfer_U_G20','held_solved_G20','transfer_solved_G20','held_expansions_G20','transfer_expansions_G20']
if pairs:
 rs=[]
 for k in keys:
  aa=sum(int(x['A_'+k]) for x in pairs);hh=sum(int(x['H_'+k]) for x in pairs);d=hh-aa;rs.append([k,fmt(aa),fmt(hh),fmt(d),f'{100*d/aa:+.2f} %' if aa else '—',sum(int(x['delta_'+k])<0 for x in pairs),sum(int(x['delta_'+k])==0 for x in pairs),sum(int(x['delta_'+k])>0 for x in pairs)])
 table(rs,['Métrica','A','H','H−A','Δ relativo','H<A','H=A','H>A'])
 add('\nLas columnas H<A y H>A describen dirección numérica, no automáticamente mejora/retroceso: cobertura y coste tienen direcciones deseables distintas.')
add('\n## 6. Datos individuales\n')
table([[x['variant'],x['seed'],x['parity_count'],fmt(int(x['learning_U'])),fmt(int(x['held_U_G20'])),fmt(int(x['transfer_U_G20'])),x['held_solved_G20'],x['transfer_solved_G20'],f"{int(x['campaign_cpu_ns'])/1e9:.2f}"] for x in seeds],['Brazo','Semilla','Paridad/20','U aprendizaje','U held G20','U transfer G20','Held resueltas','Transfer resueltas','CPU s'])
add('\n## 7. Calibración: advertencia de validez externa\n')
add('El ensayo de calibración V4 estimó un cociente medio predicción/CPU de 0,8275 para la familia de generaciones. En la nueva ejecución paralela, A presenta un cociente agregado diferente. No se cambian pesos ni umbrales a posteriori. Los contadores son deterministas, pero la CPU puede variar por concurrencia, memoria, caché y distribución de cargas. Esta desviación exige comprobar la unidad en cargas aisladas representativas de A/H y, más adelante, del banco puente antes de interpretar el margen lógico del 5 % como diferencia de rendimiento físico. No se afirma que U represente exactamente la CPU. El cociente agregado y el promedio por carga de calibración no son el mismo estimador.')
add('\n## 8. Presupuesto y siguientes pasos\n')
add('No se fija todavía un presupuesto común ni se demuestra no-inferioridad. Deben completarse y verificar ambas poblaciones, examinar la distribución de U por generación y definir el tratamiento de agotamiento (el runner actual aborta la campaña en lugar de producir una transición parcial). La medición de U sin límite no equivale a una campaña con límite. Después, preservar la comparación a igual presupuesto y ejecutar las intervenciones F siguiendo el protocolo rector. Gate 1 no está superado. No se han modificado las compuertas, la gramática, la biblioteca ni el banco de validación.')
add('\n## 9. Reproducción\n')
add('Consultar README_AH.md. Los registros completos, resúmenes, CSV, hashes, calibración congelada y scripts acompañan el paquete. Las referencias históricas proceden del ZIP de Fase 0, que no se duplica en este entregable.')
(ROOT/'INFORME_AH.md').write_text('\n'.join(lines)+'\n')
