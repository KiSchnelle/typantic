// Descriptions for the form's tests, written as describe writes them.

import type { Description, Setting } from "../src/types.ts";

export function setting(patch: Partial<Setting> = {}): Setting {
  return {
    keys: [],
    required: false,
    secret: false,
    settable: true,
    why: null,
    applies_when: null,
    output: false,
    hint: null,
    group: null,
    settings: null,
    whole: null,
    ...patch,
  };
}

// A model's description from its settings' nodes, each read under its name.
export function described(
  properties: { [name: string]: { [key: string]: unknown } },
  settings: { [name: string]: Partial<Setting> } = {},
  defs: { [name: string]: { [key: string]: unknown } } = {},
): Description {
  return {
    version: 1,
    root: false,
    schema: { type: "object", properties, $defs: defs },
    settings: Object.fromEntries(
      Object.keys(properties).map((name) => [
        name,
        setting({ keys: [name], ...settings[name] }),
      ]),
    ),
  };
}

// imgtool's resize, as the server describes it.
export const RESIZE: Description = {
  version: 1,
  root: false,
  schema: {
    description: "Resize every image in a folder.",
    properties: {
      folder: { description: "Folder with the images.", format: "path", title: "Folder", type: "string" },
      width: { default: 800, minimum: 100, title: "Width", type: "integer" },
      out: {
        default: "resized",
        description: "Where the resized images go.",
        format: "path",
        title: "Out",
        type: "string",
      },
    },
    required: ["folder"],
    title: "Resize",
    type: "object",
  },
  settings: {
    folder: setting({ keys: ["folder"], required: true }),
    width: setting({
      keys: ["width"],
      hint: { positional: false, short: null, flag: null, envvar: "IMGTOOL_WIDTH", group: null },
    }),
    out: setting({ keys: ["out"], output: true }),
  },
};

// A stand-in for formtool's connect, cut down to its server and its login,
// without their bounds and descriptions: where the server listens, and a
// login that holds a secret, its password, read where the job runs. As
// describe writes a secret, the password states no default.
export const CONNECT: Description = described(
  {
    server: { $ref: "#/$defs/Server", default: { host: "127.0.0.1", port: 8000 } },
    login: { $ref: "#/$defs/Login", writeOnly: true },
  },
  {
    server: { settings: { host: setting({ keys: ["host"] }), port: setting({ keys: ["port"] }) } },
    login: {
      required: true,
      secret: true,
      settings: {
        user: setting({ keys: ["user"], required: true }),
        password: setting({
          keys: ["password"],
          secret: true,
          hint: { positional: false, short: null, flag: null, envvar: "FORMTOOL_PASSWORD", group: null },
        }),
      },
    },
  },
  {
    Server: {
      type: "object",
      title: "Server",
      properties: {
        host: { type: "string", default: "127.0.0.1", title: "Host" },
        port: { type: "integer", default: 8000, title: "Port" },
      },
    },
    Login: {
      type: "object",
      title: "Login",
      properties: {
        user: { type: "string", title: "User" },
        password: { anyOf: [{ type: "string", format: "password", writeOnly: true }, { type: "null" }], title: "Password", writeOnly: true },
      },
      required: ["user"],
    },
  },
);
