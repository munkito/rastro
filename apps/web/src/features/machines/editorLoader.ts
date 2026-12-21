/**
 * Única entrada al trozo de CodeMirror: `import()` dinámico. Nada más importa `./yamlEditor` (una prueba lo
 * comprueba), así el editor no pesa en el bundle inicial ni en el de la página de machines.
 */
export const editorLoader = {
  load: () => import('./yamlEditor'),
}
