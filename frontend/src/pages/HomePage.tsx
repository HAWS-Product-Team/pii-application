
import { Link } from 'react-router-dom'

import ComparisonCard from '../components/ComparisonCard'
import HighestInflationCard from '../components/HighestInflationCard'

import type { HomepageData } from '../api'

interface HomePageProps {
    homepage?: HomepageData
    welcomeMessage?: string
}

export default function Homepage({
    homepage,
    welcomeMessage
}: HomePageProps) {

    const title = homepage?.title ?? 'Track Your Inflation, Not Theirs'
    const description = homepage?.description ?? welcomeMessage
    const calculateLabel = homepage?.calculateLabel ?? 'Calculate'

    return (
        <div className="w-screen mx-auto py-10 text-center">

            <h1 className="text-4xl">
                {title}
            </h1>

            <div className="max-w-2xl mx-auto px-4">
                {description && (
                    <p className="py-3" role="status">
                        {description}
                    </p>
                )}
            </div>

            <Link
                to="/upload"
                className="bg-[#33B4A8] rounded-full text-white px-10 py-1"
            >
                {calculateLabel}
            </Link>

            <div className="px-4">
                <div className="flex justify-center space-x-5 py-5 my-5 px-5 border-[#33B4A8] border-2 rounded-lg max-w-2xl mx-auto">
                    <ComparisonCard />
                    <HighestInflationCard />
                </div>
            </div>

        </div>
    )
}
