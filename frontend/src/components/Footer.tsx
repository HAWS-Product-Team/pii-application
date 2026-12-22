
import type { ApiLink } from '../api'

interface FooterProps {
    links: ApiLink[]
}

export default function Footer({ links }: FooterProps) {
    const footerLinks = links.filter(
        (link) => link.rel.startsWith('footer:')
    )

    return (
        <footer className="bg-[#6BADA0] w-screen">
            <div className="max-w-4xl mx-auto px-6 py-6">

                {footerLinks.length > 0 && (
                    <nav className="flex justify-center gap-8 mb-3 border-b py-2">
                        {footerLinks.map((link) => (
                            <span
                                key={link.rel}
                                className="text-sm font-mono text-white/70"
                            >
                                {link.label ?? link.rel}
                            </span>
                        ))}
                    </nav>
                )}

                <p className="text-center text-white text-sm font-mono">
                    © 2026 Personal Inflation Index Tracker. Track What Matters.
                </p>

            </div>
        </footer>
    )
}
