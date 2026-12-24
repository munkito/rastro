# Aviso legal y de uso responsable

*English summary at the end.*

Rastro es software libre para investigar con fuentes abiertas (OSINT). Es una herramienta: lo que se haga con ella es
responsabilidad de quien la despliega y de quien la usa. Este aviso no es asesoramiento jurídico; ante la duda, consulta
con tu delegado de protección de datos o con un abogado.

## 1. Quién responde de qué

- **Quien despliega Rastro** (la organización o la persona que lo instala) es, a efectos del RGPD, normalmente el
  **responsable del tratamiento** de los datos personales que se guarden en él. Decide quién tiene acceso, qué fuentes
  se activan y durante cuánto tiempo se guardan los datos.
- **Quien lo usa** debe hacerlo dentro de su función, con una finalidad legítima y siguiendo las instrucciones del
  responsable.
- **Los autores del software** no tratan los datos de ningún despliegue, no reciben nada de lo que se guarda y no
  ofrecen ningún servicio de datos. El software se ofrece «tal cual», sin garantías (ver las secciones 15 y 16 de la
  [licencia](../LICENSE)).

## 2. Datos personales y RGPD

Muchas consultas OSINT devuelven datos personales (nombres, correos, teléfonos, cuentas, direcciones IP de personas).
Que un dato sea público **no** significa que se pueda tratar sin más. Antes de investigar a personas:

- **Base jurídica:** cada caso de Rastro exige indicar su finalidad y su base jurídica (art. 6 RGPD: por ejemplo,
  interés legítimo con su ponderación, obligación legal o misión de interés público). Si no tienes una, no sigas.
- **Minimización:** consulta solo lo necesario para la finalidad. Los transforms que traen datos personales están
  marcados y piden confirmación.
- **Retención:** cada caso tiene una fecha de retención. Al vencer, si no se prorroga con motivo, Rastro avisa y purga
  los datos personales del caso. La purga **no alcanza** la auditoría (que guarda recuentos y el nombre y la
  descripción del caso), los avisos ya enviados ni las copias de seguridad: quien despliega Rastro debe tenerlo en su
  registro de tratamientos y en su política de copias. Detalle en
  [la guía de administración](usuario/administracion.md#retención-y-purga).
- **Derechos de los interesados:** el responsable debe poder atender el acceso, la rectificación, la supresión y la
  oposición. La auditoría y la procedencia de cada dato ayudan a hacerlo.
- **Categorías especiales y menores:** no investigues datos de salud, ideología, religión, orientación sexual, origen
  étnico, datos biométricos ni a menores salvo que una norma lo permita expresamente.
- **Evaluación de impacto:** si el tratamiento es a gran escala o sistemático sobre personas, puede ser obligatoria una
  evaluación de impacto (art. 35 RGPD).

## 3. Usos prohibidos

No uses Rastro para:

- acosar, intimidar, perseguir o vigilar a personas sin una base legal (incluido el acoso por internet y el *doxxing*);
- elaborar perfiles de personas por su ideología, religión, salud, orientación sexual u origen;
- acceder sin autorización a sistemas, cuentas o datos, ni para probar credenciales filtradas;
- discriminar, chantajear o cometer fraude;
- cualquier fin que viole la ley aplicable en tu país o en el de las personas investigadas.

Los transforms **activos** (los que tocan el objetivo, como un escaneo de puertos) dejan rastro y pueden ser ilegales sin
permiso del propietario del sistema. Úsalos solo con autorización.

## 4. Condiciones de las fuentes

Rastro se conecta a servicios de terceros. **Cada uno tiene sus propias condiciones de uso**, y quien activa una fuente y
pone su clave las acepta y debe cumplirlas: límites de consultas, prohibición de uso comercial o de redistribuir los
datos, atribución obligatoria, etc. Algunas solo permiten uso personal o no comercial. La lista de fuentes, con sus
condiciones conocidas, está en [fuentes.md](fuentes.md); compruébalas en la web de cada proveedor, porque cambian.

Que Rastro incluya un conector no significa que su uso esté permitido en tu caso, ni que el proveedor respalde Rastro.

## 5. Marcas

Rastro no está afiliado, patrocinado ni respaldado por ningún fabricante de otras herramientas de análisis de vínculos
ni por los proveedores de las fuentes. Los nombres de productos y servicios de terceros son marcas de sus propietarios y
se usan solo para identificarlos o para la compatibilidad de formatos y protocolos (por ejemplo, TRX y `.mtgx`).

---

## English summary

Rastro is a tool; whoever deploys it is normally the GDPR data controller for what it stores, and users must act within
a legitimate, documented purpose. Each case requires a purpose and legal basis (Art. 6 GDPR), a retention date and
minimisation; personal data is purged when retention expires (the purge does not reach the audit log, which keeps
counts and the case name and description, notifications already sent, or backups). Do not use Rastro to harass, stalk, profile or unlawfully
surveil people, to access systems without authorisation, or for any unlawful purpose; active transforms require the
target owner's permission. Every data source has its own terms, which whoever enables it accepts. Rastro is not
affiliated with any other link-analysis vendor or data provider. This is not legal advice; the software is provided
"as is" under the AGPL-3.0.
