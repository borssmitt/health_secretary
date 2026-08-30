document.addEventListener("DOMContentLoaded", () => {
    const menuToggle = document.querySelector(".menu-toggle");
    const nav = document.querySelector(".main-nav");

    if (menuToggle && nav) {
        menuToggle.addEventListener("click", () => {
            nav.classList.toggle("is-open");
            menuToggle.classList.toggle("is-open");
            menuToggle.setAttribute(
                "aria-expanded",
                nav.classList.contains("is-open") ? "true" : "false"
            );
        });

        nav.querySelectorAll("a").forEach(link => {
            link.addEventListener("click", () => {
                nav.classList.remove("is-open");
                menuToggle.classList.remove("is-open");
                menuToggle.setAttribute("aria-expanded", "false");
            });
        });
    }

    const observer = new IntersectionObserver(
        entries => {
            entries.forEach(entry => {
                if (entry.isIntersecting) {
                    entry.target.classList.add("is-visible");
                    observer.unobserve(entry.target);
                }
            });
        },
        { threshold: 0.12 }
    );

    document.querySelectorAll(".reveal").forEach(item => observer.observe(item));
});

document.addEventListener("click", (event) => {
    const accountMenu = document.querySelector(".account-menu");
    const accountTrigger = document.querySelector(".account-trigger");

    if (!accountMenu || !accountTrigger) return;

    if (accountTrigger.contains(event.target)) {
        const isOpen = accountMenu.classList.toggle("is-open");
        accountTrigger.setAttribute("aria-expanded", isOpen ? "true" : "false");
        return;
    }

    if (!accountMenu.contains(event.target)) {
        accountMenu.classList.remove("is-open");
        accountTrigger.setAttribute("aria-expanded", "false");
    }
});
