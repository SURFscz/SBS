import React from "react";
import {cleanup, render, waitFor} from "@testing-library/react";
import {afterEach, expect, test, vi} from "vitest";
import ServiceDenied from "../../pages/service-denied/ServiceDenied";
import MissingAttributes from "../../pages/missing-attributes/MissingAttributes";
import ServerError from "../../pages/server-error/ServerError";

vi.mock("../../api", () => ({
    reportError: vi.fn(),
    serviceInfo: () => Promise.resolve({
        organisations: [{co_creation: true}],
        user_name: "John O'Doe",
        user_email: "john@example.org",
        schac_home_organisation: "example.org",
        support_email: "admin@example.org",
        service_connection_allowed: true
    })
}));

const payload = `<img src="x" class="injected">'"`;

const visit = params => window.history.pushState({}, "", `/?${new URLSearchParams(params)}`);

afterEach(cleanup);

test("service-denied does not render HTML from query parameters", async () => {
    visit({service_name: payload, entity_id: payload, issuer_id: payload, user_id: payload, error_status: payload});
    const {container} = render(<ServiceDenied history={{push: vi.fn()}}/>);
    await waitFor(() => expect(container.querySelector("h1")).not.toBeNull());

    expect(container.querySelector(".injected")).toBeNull();
    expect(container.querySelector("h1").textContent).toContain(payload);
});

test("service-denied keeps special characters in the contact mail link", async () => {
    visit({service_name: "R&D 'cloud'"});
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    const {findByText} = render(<ServiceDenied history={{push: vi.fn()}}/>);
    (await findByText("Request access")).closest("button").click();

    const href = decodeURIComponent(click.mock.contexts[0].href);
    expect(href).toContain("Request access to R&D 'cloud'");
    expect(href).toContain("Name: John O'Doe");
    click.mockRestore();
});

test("missing-attributes does not render HTML from query parameters", () => {
    visit({aud: payload, iss: payload, sub: payload});
    const {container} = render(<MissingAttributes/>);

    expect(container.querySelector(".injected")).toBeNull();
});

test("server-error does not render HTML from query parameters", () => {
    visit({reason: "ssid_failed", code: payload, msg: payload});
    const {container} = render(<ServerError/>);

    expect(container.querySelector(".injected")).toBeNull();
});
