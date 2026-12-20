(() => {
    const root = document.documentElement;
    const toggle = document.getElementById('navigation-toggle');
    const header = document.querySelector('.site-header');

    const sidebar = document.getElementById('navigation-column');

    if (toggle && sidebar) {
        function showNavigation(state) {
            root.dataset.navigation = state;
            toggle.setAttribute('aria-expanded', String(state !== 'collapsed'));
            const label = state === 'expanded' ? 'Collapse navigation' :
                state === 'preview' ? 'Keep navigation open' : 'Expand navigation';
            toggle.setAttribute('aria-label', label);
            toggle.title = label;
        }

        function closePreview() {
            if (root.dataset.navigation === 'preview') showNavigation('collapsed');
        }

        // Only an explicit toggle changes the preference carried between pages.
        toggle.addEventListener('click', () => {
            const state = root.dataset.navigation === 'expanded' ? 'collapsed' : 'expanded';
            showNavigation(state);
            try { localStorage.setItem('asset-navigation', state); } catch (error) { /* Storage may be disabled. */ }
        });

        // A stationary pointer after following a link should not reopen the menu.
        sidebar.addEventListener('pointermove', (event) => {
            if (event.pointerType === 'mouse' && root.dataset.navigation === 'collapsed') {
                showNavigation('preview');
            }
        });
        sidebar.addEventListener('pointerleave', closePreview);
        sidebar.addEventListener('click', (event) => {
            if (event.target.closest('.side-nav-link')) closePreview();
        });
        window.addEventListener('blur', closePreview);
        window.addEventListener('pageshow', (event) => {
            if (!event.persisted) return;
            closePreview();
            try {
                showNavigation(localStorage.getItem('asset-navigation') === 'expanded' ? 'expanded' : 'collapsed');
            } catch (error) { /* Keep the current state if storage is disabled. */ }
        });
        document.addEventListener('keydown', (event) => {
            if (event.key !== 'Escape' || root.dataset.navigation === 'collapsed') return;
            if (root.dataset.navigation === 'preview') closePreview();
            else toggle.click();
            toggle.focus();
        });
        showNavigation(root.dataset.navigation);
    }

    // Keep the navigation below the header, including when it wraps on mobile.
    if (header) {
        const updateHeaderHeight = () => root.style.setProperty('--header-height', `${header.offsetHeight}px`);
        updateHeaderHeight();
        if ('ResizeObserver' in window) new ResizeObserver(updateHeaderHeight).observe(header);
        else window.addEventListener('resize', updateHeaderHeight);
    }

    // Filters are intentionally closed on arrival, search, and browser Back.
    function closeSearchCriteria() {
        document.getElementById('search-criteria')?.removeAttribute('open');
    }
    window.addEventListener('pageshow', closeSearchCriteria);
    document.getElementById('inventory-search')?.addEventListener('submit', closeSearchCriteria);
})();
