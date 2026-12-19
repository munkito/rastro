# ADR 0011 — Importar pasa por el servidor, en el worker, como operaciones normales

- Estado: aceptada (diseño de F4 aprobado por el usuario el 19/12/2026)
- Fecha: 19/12/2026

## Contexto

Un fichero puede traer 100.000 entidades. Analizarlo en el navegador obligaría a confiar en el cliente para
validar y fusionar, y la fusión solo existe en el servidor (ADR 0002).

## Decisión

1. El navegador sube el fichero en crudo; la API comprueba permisos, base jurídica, tamaño y formato, lo guarda en
   `import_jobs` (bytea) y, si hace falta, devuelve la vista previa para el asistente.
2. El worker (`run_import`) lo analiza con el plugin en un hilo (5 min como mucho), valida cada entidad y enlace con
   los esquemas de la API (`core/imports/build.py`) y lo aplica con `submit_ops` en lotes de 5.000, autor
   `import:<usuario>`, en **una sola transacción**: entra entera o no entra nada. Cada elemento recibe una
   procedencia «Importado de <fichero>» (`transform_id` `import.<formato>`), además de la original del `.rastro`.
3. Una importación activa por grafo; dos a la vez en el worker (contador en Redis).
4. El estado se consulta por sondeo. Al terminar, el navegador apila en deshacer la inversa del rango de `seq`
   que ocupó, con el mismo `invert()` de la edición manual.

## Consecuencias

- Mientras dura la transacción, el grafo queda bloqueado para escribir: otras ediciones esperan. Se acepta a cambio
  de la atomicidad; con 100.000 entidades el objetivo es menos de 60 s.
- Cancelar en marcha deshace la transacción y no deja nada.
- El fichero vive en la BD como mucho 24 h y se borra al terminar.
