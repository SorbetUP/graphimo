let token;
export async function initialize() {
    const r = await fetch('/api/bootstrap');
    if (!r.ok)
        throw Error('Cannot initialize Graphimo');
    token = (await r.json()).token;
}
export async function request(path, data) {
    const options = { headers: { 'X-Graphimo-Token': token } };
    if (data !== undefined) {
        options.method = 'POST';
        options.headers['Content-Type'] = 'application/json';
        options.body = JSON.stringify(data);
    }
    const r = await fetch('/api/' + path, options);
    if (!r.ok) {
        let detail;
        try {
            detail = (await r.json()).detail;
        }
        catch {
            detail = r.statusText;
        }
        throw Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
    }
    return r.json();
}
