// Common DOM helpers for the trusted application only.
export const byId = id => document.getElementById(id);

export function element(tag, className = '', text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
}
