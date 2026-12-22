
import { Link, useLocation } from 'react-router-dom'
import type { ApiLink } from '../api'

interface NavbarProps {
    links: ApiLink[]
}

const routeMap: Record<string, string> = {
    home: '/',
    upload: '/upload',
}

export default function Navbar({ links }: NavbarProps) {
    const { pathname } = useLocation()

    const navigationLinks = links.filter(
        (link) => routeMap[link.rel] !== undefined
    )

    return (
        <nav className="bg-[#33B4A8] w-screen px-6 py-3">
            <div className="flex items-center justify-center">
                <div className="flex items-center space-x-6">
                    {navigationLinks.map((link) => {
                        const to = routeMap[link.rel]

                        const label =
                            link.label ??
                            link.rel.charAt(0).toUpperCase() +
                            link.rel.slice(1)

                        const isActive = pathname === to

                        return (
                            <Link
                                key={link.rel}
                                to={to}
                                className={`text-sm font-mono transition-colors ${
                                    isActive
                                        ? 'text-white border-b-2 border-white pb-0.5'
                                        : 'text-white/70 hover:text-white'
                                }`}
                            >
                                {label}
                            </Link>
                        )
                    })}
                </div>
            </div>
        </nav>
    )
}
