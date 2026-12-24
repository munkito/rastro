# Machines

Una machine es una receta en YAML que encadena transforms y pasos de filtrado sobre las entidades que eliges: por
ejemplo, «dado un dominio, busca sus subdominios, resuélvelos y mira los puertos de las IP públicas». Se ejecuta en el
servidor, paso a paso, y puedes pausarla, reanudarla o cancelarla.

Si solo necesitas un transform sobre unas entidades, usa el menú de transforms; una machine compensa cuando repites
siempre la misma secuencia.

## Lo esencial

- **Lanzar:** selecciona entidades, abre el menú contextual y elige una machine en la sección «Machines». Se te enseñan
  sus pasos, los avisos de las fuentes y qué pasos gastan cuota o tratan datos personales; hay que confirmarlos.
- **Mismos permisos que tú:** cada paso es un transform normal, con tus cuotas, la base jurídica del caso, la
  caché, la procedencia y la auditoría. Si dejas de tener acceso a mitad, la machine se detiene con error.
- **Una activa por grafo y usuario.**
- **Propias o de paquete:** las de paquete son de solo lectura (puedes duplicarlas para editarlas); las propias las ven
  todos y solo las edita su autor o un administrador.
- Pueden dispararse solas cuando aparecen entidades nuevas (triggers) o por programación.

![Lista de machines](../capturas/F5/machines-lista.png)

![Una machine en ejecución](../capturas/F5/machines-ejecucion.png)

## Referencia completa

El formato YAML, los pasos, los triggers, las programaciones y los límites están en
[docs/machines.md](../machines.md).
