import pathlib, os
os.chdir(r'C:\Users\RC\Desktop\API\saksham-chat')

css = '@import "tailwindcss";\n\n:root {\n  --bg: #0f0f0f;\n  --surface: #1a1a1a;\n  --surface-2: #242424;\n  --border: #2e2e2e;\n  --text: #ececec;\n  --text-muted: #888;\n  --accent: #f97316;\n  --accent-dim: rgba(249,115,22,0.15);\n  --green: #22c55e;\n  --red: #ef4444;\n  --radius: 10px;\n}\n\n* { box-sizing: border-box; margin: 0; padding: 0; }\n\nbody {\n  background: var(--bg);\n  color: var(--text);\n  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;\n  font-size: 15px;\n  line-height: 1.6;\n}\n\n::-webkit-scrollbar { width: 6px; }\n::-webkit-scrollbar-track { background: transparent; }\n::-webkit-scrollbar-thumb { background: var(--border); border-radius: 3px; }\n'
pathlib.Path('app/globals.css').write_text(css, encoding='utf-8')

layout = 'import type { Metadata } from "next";\nimport "./globals.css";\n\nexport const metadata: Metadata = {\n  title: "Saksham \u2014 H/West Livelihood Assistant",\n  description: "AI-powered livelihood advisory for H/West Ward, Mumbai",\n};\n\nexport default function RootLayout({ children }: { children: React.ReactNode }) {\n  return (\n    <html lang="en">\n      <body>{children}</body>\n    </html>\n  );\n}\n'
pathlib.Path('app/layout.tsx').write_text(layout, encoding='utf-8')

next_cfg = 'import type { NextConfig } from "next";\n\nconst nextConfig: NextConfig = {\n  async rewrites() {\n    return [\n      {\n        source: "/api/gateway/:path*",\n        destination: "http://localhost:8000/:path*",\n      },\n    ];\n  },\n};\n\nexport default nextConfig;\n'
pathlib.Path('next.config.ts').write_text(next_cfg, encoding='utf-8')

print('globals.css OK')
print('layout.tsx OK')
print('next.config.ts OK')
