# TypeScript packages 0.4.2 (first npm release)

The three browser packages are published to npm for the first time, all at `0.4.2` so the version
matches the Python distributions they talk to. They carry no change to Python behavior.

| Package | Purpose | Depends on |
|---|---|---|
| `@novirhiza/tether-client` | React-free typed client for the versioned HTTP API, with runtime response validation and a reconnecting event-stream follower | `ajv`, `ajv-formats` |
| `@novirhiza/tether-react` | `ClientProvider`, session and capability query hooks, `useCommand` and `useSessionFeed` | `@novirhiza/tether-client`, `@tanstack/react-query`; `react` as a peer |
| `@novirhiza/tether-ui` | Replaceable session components and an optional stylesheet, `@novirhiza/tether-ui/styles.css` | `@novirhiza/tether-client`, `@novirhiza/tether-react`; `react` as a peer |

## Install

```sh
npm install @novirhiza/tether-client @novirhiza/tether-react @novirhiza/tether-ui react react-dom
```

`@novirhiza/tether-client` alone is enough for a non-React application. See the [React guide](../react.md)
for composition and the [HTTP API guide](../web-api.md) for the wire contract and authentication
boundary. Each package is licensed MIT OR Apache-2.0.

## What is in the packages

- Each tarball ships compiled ECMAScript modules, type declarations and source maps from `dist`,
  the license files and a `NOTICE`. `@novirhiza/tether-ui` also ships `styles/tokens.css`.
- Each package declares one entry point, `.`, with `types` and `import` conditions. Internal paths
  are not public.
- Counters that exceed JavaScript's safe integer range decode as `bigint`.
- Releases are published from CI with npm provenance, so each version links to the source commit
  and workflow run that built it.

## Compatibility

- Tested with React 19.3.1, which the packages pin as their peer version.
- Node `^22.22.2 || ^24.15.0 || >=26.0.0` builds the workspace.
- The client targets the HTTP API of the Python `0.4.2` release of `novirhiza-tether-web-api`.

## Upgrading

There is no earlier npm version. The workspace development version `0.2.0-dev.0` was never
published.
