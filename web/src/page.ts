// What the server tells the page, written into index.html as one data block:
// the package, its version, the machine, and the mark as a data: address.

import type { PageData } from "./types.ts";

export function readPage(root: ParentNode = document): PageData {
  const text = root.querySelector("script#page")?.textContent;
  if (!text) {
    throw new Error("the page holds no data block: the server writes it into index.html");
  }
  return JSON.parse(text) as PageData;
}
