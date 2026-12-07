# Search launch for Waylanta

The intended canonical domain is https://waylanta.co.uk. Search indexing is off by default. Local development and temporary previews must remain non-indexable; they expose a noindex robots meta tag and do not advertise a sitemap.

For a production build serving the verified permanent domain, pass `--build-arg WAYLANTA_SEARCH_INDEXING=true` to the web Docker build. This value is evaluated at build time, not when starting the container. Do not enable it on a temporary tunnel or preview. Ensure the public production host routes both the web app and its directory API correctly, and enforce HTTPS and a single canonical host before launch.

After launch, verify the domain in Google Search Console, submit https://waylanta.co.uk/sitemap.xml, inspect representative pages and monitor indexing, queries and errors. Sitemap entries cover public, stable guidance and directory entry pages; they do not imply indexing or ranking. Add reliable and genuinely useful listing pages before expanding the sitemap. Keep admin and provider management pages out of the index.

Maintain accurate sources, clear content ownership and review dates for bereavement guidance. Do not create thin, automatically generated local pages or fake ratings. Improve listings and citations, and measure performance in Search Console. No implementation can guarantee first place in search.
