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
- **Project Connection** requires a signed-in Joomla identity. The optional
  `local-status` alias also requires `core.admin` and probes three fixed local
  health URLs without credentials. Never publish connection output in a public cache.

## Private connection configuration

A server administrator can supply `project-connections.json` one directory above
the Joomla document root. Keep this file outside all public web roots, readable only
by the server account. No such file or credential is included. Top-level keys are
numeric Joomla user IDs. Each user maps connection aliases to objects with a
`type`, an exact HTTPS `url` and an optional server-only bearer `token`.
Only use a scoped credential authorized for that particular user and Project.

- `api` and `simulation` read JSON over GET and return only explicitly named
  scalar keys in the binding's `fields` array, up to 16.
- `models` reads an OpenAI-compatible model list and displays IDs.
- `mcp` initializes a Streamable HTTP connection, acknowledges initialization and
  lists tools from the first result page. It never calls tools.

The module caps output at 50 rows and each response at 512 KiB. It does not start
simulations, run inference, send trades, or grant access to an application account.
A missing binding or a guest produces no private output.
