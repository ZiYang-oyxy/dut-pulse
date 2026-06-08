import type { HostListItem } from "../types";
import type { HostTags } from "./localStore";

export function filterHostsByLocalTags(
  hosts: HostListItem[],
  localTags: string[],
  hostTags: HostTags,
) {
  if (localTags.length === 0) return hosts;
  return hosts.filter((host) => {
    const tags = hostTags[host.id] ?? [];
    return localTags.every((tag) => tags.includes(tag));
  });
}
