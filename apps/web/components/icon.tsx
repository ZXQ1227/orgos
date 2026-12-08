"use client";

export type IconName =
  | "home"
  | "target"
  | "list-checks"
  | "building"
  | "bot"
  | "inbox"
  | "sparkles"
  | "file-check"
  | "clipboard-list"
  | "git-fork"
  | "play-circle"
  | "shield-check"
  | "refresh";

const paths: Record<IconName, string> = {
  home: "M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5.5v-6.5h-5V21H4a1 1 0 0 1-1-1v-9.5z",
  target: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm0-4a5 5 0 1 0 0-10 5 5 0 0 0 0 10zm0-3a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  "list-checks": "M3 6l1.5 1.5L7 5m-4 7l1.5 1.5L7 11m-4 7l1.5 1.5L7 17m4-11h10m-10 6h10m-10 6h10",
  building: "M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16M2 21h20M16 9h3a1 1 0 0 1 1 1v11M8 7h2m2 0h1M8 11h2m2 0h1M8 15h2m2 0h1",
  bot: "M12 3v3M5 9a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v7a3 3 0 0 1-3 3H8a3 3 0 0 1-3-3V9zm-2 4h2m14 0h2M9.5 12.5h.01M14.5 12.5h.01M9.5 16h5",
  inbox: "M3 13l2.2-7.5A2 2 0 0 1 7.1 4h9.8a2 2 0 0 1 1.9 1.5L21 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-6zm0 0h5.5l1.5 2.5h4l1.5-2.5H21",
  sparkles: "M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8L12 3zm6.5 12l.9 2.1 2.1.9-2.1.9-.9 2.1-.9-2.1-2.1-.9 2.1-.9.9-2.1z",
  "file-check": "M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9l-6-6zm0 0v6h6M9 15l2 2 4-4",
  "clipboard-list": "M9 4h6a1 1 0 0 1 1 1v1H8V5a1 1 0 0 1 1-1zM8 5H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2M8 11h.01M11 11h5M8 15h.01M11 15h5",
  "git-fork": "M6 6a2 2 0 1 0 0-4 2 2 0 0 0 0 4zm12 0a2 2 0 1 0 0-4 2 2 0 0 0 0 4zm-6 16a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM6 6v3a3 3 0 0 0 3 3h6a3 3 0 0 0 3-3V6M12 12v6",
  "play-circle": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zm-2-12.5l6 3.5-6 3.5v-7z",
  "shield-check": "M12 3l7 3v5c0 4.5-3 8.2-7 10-4-1.8-7-5.5-7-10V6l7-3zm-2.5 9l1.8 1.8 3.7-3.8",
  refresh: "M20 12a8 8 0 1 1-2.3-5.7L20 8.5M20 4v4.5h-4.5",
};

export function Icon({ name, size = 16 }: { name: IconName; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.65}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  );
}
