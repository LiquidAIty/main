# Joomla tools for Nx

This private npm package contains the Node.js executors, module sources and schemas.
Install its tarball in an Nx workspace. Use the Joomla ZIPs in **System → Install → Extensions**.
No command below starts services, builds the main client or publishes pages.

## Build in the source workspace

```powershell
$env:NX_ISOLATE_PLUGINS='false'
$env:NX_DAEMON='false'
npx --no-install nx run nx-joomla:inspect-template --archive="C:/path/to/template.zip" --skip-nx-cache
npx --no-install nx run nx-joomla:modules --skip-nx-cache
npx --no-install nx run nx-joomla:pack --skip-nx-cache
node --test packages/nx-joomla/inspect-template.test.cjs packages/nx-joomla/modules/modules.test.cjs
```

The optional `--sha256=<64 hexadecimal digits>` pins the original archive.
The inspector supports a root site template or a WarpTheme-style system installer
with `template/templateDetails.xml`. It checks declared files, languages, media,
positions and bundled system plugin manifests without extracting files or running PHP.
An inspection cannot establish vendor safety or live compatibility.

## Use the installed plugin

Set the executor on an Nx project target to `@workspace/nx-joomla:modules` with
caching disabled. No target options are required. The four installers and their combined
`pkg_projectmodules.zip` are written to `dist/packages/nx-joomla/modules`.
Install either the combined package or the individual modules. The combined package
lets Joomla track all four children. Assign modules to menu items and viewing levels
in Joomla. Installing the package does not publish any module instance.

The `@workspace/nx-joomla:inspect-template` executor accepts `archive` and optionally
`sha256`. The separate `@workspace/nx-joomla:package` executor is only for a caller
that supplies the original source layout with a declared template, explicit assets
and `extensions/com_projectapp`. It does not recreate those sources or convert vendor ZIPs.

## Configure the modules

- **Project Canvas** uses React Flow. Assign one instance to a visible template
  position on each desired menu item. Assign its children to an otherwise unrendered
  source position, initially `project-canvas`. The default camera fits the visible
  modules. Set initial coordinates in the module configuration, for example
  `{"82":{"x":24,"y":48,"width":520}}` for module 82. Drag the top edge to move
  a block, double-click it or focus the edge and press Enter to zoom to it. Runtime
  movement is temporary. A page may dispatch a `project:focus` event on the canvas
  host with the child module ID in `detail`. Native content stays in the document.
- **Project Model** loads a self-contained local GLB under `images/`, up to 32 MiB,
  and supports orbit and zoom. Use the actual site file path. Remote dependencies,
  file traversal and arbitrary script inputs are unsupported.
- **Project Chart** draws a D3 bar chart from a JSON array with one string `label`
  and one numeric `value` per item. Positive and negative values share a zero line.
  The table remains available to screen readers.
- **Project Connection** links an authorized administrator to the native Project articles component. The website has no upstream host, API token or model credential field. The component checks a pinned Ed25519 public key, the signed audience, timestamp, source and revision, and rejects replay. Publication requires a separate editorial action. The one-use Docker transfer test never exports its signing secret. This module does not call models or execute tools.
