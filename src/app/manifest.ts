import type {MetadataRoute} from 'next'

export default function manifest(): MetadataRoute.Manifest {
    return {
        "name": "Mithril Animation Studio",
        "theme_color": "#000000",
        "background_color": "#000000",
        "short_name": "Mithril",
        "id": "mithril_app",
        "description": "Mithril an internal workflow that converts original source into structured short animation drafts.",
        "icons": [
        {
            "src": "/icons/192x192.png",
            "sizes": "192x192",
            "type": "image/png"
        },
        {
            "src": "/icons/256x256.png",
            "sizes": "256x256",
            "type": "image/png"
        },
        {
            "src": "/icons/512x512.png",
            "sizes": "512x512",
            "type": "image/png"
        }
    ],
    "start_url": "/",
    "display": "standalone",
    "orientation": "portrait"
    }
}