import React, {useEffect, useState} from "react";
import "./ServiceDenied.scss";
import NoAccessIcon from "../../icons/service-denied-1.svg?react";
import LogonPrevIcon from "../../icons/service-denied-2.svg?react";
import HappyIcon from "../../icons/landing/happy.svg?react";
import ErrorInfoIcon from "../../icons/service-denied-3.svg?react";
import I18n from "../../locale/I18n";
import DOMPurify from "dompurify";
import {capitalize, escapeHtml, isEmpty} from "../../utils/Utils";
import {serviceInfo} from "../../api";
import Button from "../../components/button/Button";
import SpinnerField from "../../components/redesign/spinner-field/SpinnerField";

export default function ServiceDenied(props) {

    const urlSearchParams = new URLSearchParams(window.location.search);

    const serviceName = urlSearchParams.get("service_name");
    const userId = urlSearchParams.get("user_id");
    const entityId = urlSearchParams.get("entity_id");
    const issuerId = urlSearchParams.get("issuer_id");
    const status = urlSearchParams.get("error_status");

    const [serviceConnectionAllowed, setServiceConnectionAllowed] = useState(true);
    const [loading, setLoading] = useState(true);
    const [organisations, setOrganisations] = useState([]);
    const [schacHomeOrganisation, setSchacHomeOrganisation] = useState("");
    const [userName, setUserName] = useState("");
    const [userEmail, setUserEmail] = useState("");
    const [supportEmail, setSupportEmail] = useState("");

    useEffect(() => {
        serviceInfo(entityId, userId)
            .then(res => {
                setOrganisations(res.organisations);
                setUserName(res.user_name);
                setUserEmail(res.user_email)
                setSchacHomeOrganisation(res.schac_home_organisation || I18n.t("welcome.unknown"));
                setSupportEmail(res.support_email);
                setServiceConnectionAllowed(res.service_connection_allowed);
                setLoading(false);
            })
            .catch(() => props.history.push("/404"));
    }, [entityId, userId, props.history]);

    const invitationsBlock = () => {
        return (
            <div className="service-denied-info">
                <LogonPrevIcon/>
                <div className="header-left info">
                    <h4>{I18n.t("serviceDenied.invitationsTitle")}</h4>
                    <p dangerouslySetInnerHTML={{
                        __html: DOMPurify.sanitize(I18n.t("serviceDenied.invitationsSubTitle", {
                            serviceName: escapeHtml(serviceName)
                        }))
                    }}/>
                    <ul>
                        <li dangerouslySetInnerHTML={{__html: DOMPurify.sanitize(I18n.t("serviceDenied.invitationsBullets.invited"))}}/>
                        <li dangerouslySetInnerHTML={{
                            __html: DOMPurify.sanitize(I18n.t("serviceDenied.invitationsBullets.login", {
                                schacHome: escapeHtml(schacHomeOrganisation)
                            }))
                        }}/>
                    </ul>
                </div>
            </div>
        )
    }

    const contactAction = () => {
        const link = document.createElement("a");
        link.target = "_blank";
        if (supportEmail.startsWith("http")) {
            link.href = supportEmail;
        } else {
            const href =
                I18n.t("serviceDenied.contactEmail", {
                    supportEmail: escapeHtml(supportEmail),
                    serviceName: escapeHtml(serviceName),
                    userName: escapeHtml(userName),
                    userEmail: escapeHtml(userEmail),
                    schacHome: escapeHtml(schacHomeOrganisation)
                });
            //Parse instead of regex, so the escaped values are decoded again
            link.href = new DOMParser().parseFromString(href, "text/html").querySelector("a").getAttribute("href");
        }
        link.click();
    };

    const gainingAccessBlock = () => {
        const mayCreateOrRequest = !isEmpty(organisations) && serviceConnectionAllowed;
        const mayCreate = !isEmpty(organisations) && organisations.some(org => org.co_creation) && serviceConnectionAllowed;
        return (
            <div className="service-denied-info">
                <HappyIcon/>
                <div className="header-left info">
                    <h4>{I18n.t("serviceDenied.gainingAccessTitle")}</h4>
                    <ul>
                        <li dangerouslySetInnerHTML={{
                            __html: DOMPurify.sanitize(I18n.t("serviceDenied.gainingAccessBullets.pointed", {
                                serviceName: escapeHtml(serviceName)
                            }))
                        }}/>
                        {mayCreateOrRequest && <li dangerouslySetInnerHTML={{
                            __html: DOMPurify.sanitize(I18n.t("serviceDenied.gainingAccessBullets.request", {
                                action: I18n.t(`serviceDenied.${mayCreate ? "create" : "request"}`),
                                schacHome: escapeHtml(schacHomeOrganisation)
                            }))
                        }}/>}
                        {!isEmpty(supportEmail) && <li dangerouslySetInnerHTML={{
                            __html: DOMPurify.sanitize(I18n.t("serviceDenied.gainingAccessBullets.contact", {
                                contact: I18n.t(`serviceDenied.${supportEmail.startsWith("http") ? "contactUrl" : "contactEmail"}`, {
                                    supportEmail: escapeHtml(supportEmail),
                                    serviceName: escapeHtml(serviceName),
                                    userName: escapeHtml(userName),
                                    userEmail: escapeHtml(userEmail),
                                    schacHome: escapeHtml(schacHomeOrganisation)
                                })
                            }))
                        }}/>}
                    </ul>
                    <div className="actions">
                        {mayCreateOrRequest &&
                            <Button txt={I18n.t(`serviceDenied.${mayCreate ? "create" : "request"}Collaboration`)}
                                    onClick={() => props.history.push("/new-collaboration")}
                            />
                        }
                        {!isEmpty(supportEmail) &&
                            <Button txt={I18n.t(`serviceDenied.requestAccess`)}
                                    onClick={contactAction}
                            />}
                    </div>
                </div>
            </div>
        )
    }

    const gettingSupportBlock = () => {
        return (
            <div className="service-denied-info  ticket">
                <ErrorInfoIcon/>
                <div className="header-left info">
                    <h4>{I18n.t("serviceDenied.supportTitle")}</h4>
                    <p className={"status"}
                       dangerouslySetInnerHTML={{
                           __html: DOMPurify.sanitize(I18n.t("serviceDenied.supportBullets.solutions", {
                               subject: I18n.t("sfo.subject", {name: escapeHtml(serviceName)}),
                               entityId: escapeHtml(entityId),
                               issuerId: escapeHtml(issuerId),
                               userId: escapeHtml(userId),
                               timestamp: timestamp
                           }))
                       }}/>
                    {/^\d+$/.test(status) && <p className={"status"}
                                  dangerouslySetInnerHTML={{__html: DOMPurify.sanitize(I18n.t(`sfo.info${status}`, {name: escapeHtml(serviceName)}))}}/>}
                    <p className="status">{I18n.t("serviceDenied.supportSubTitle")}</p>

                    <div className="session-info">
                        <span>{I18n.t("sfo.entityId")}</span>
                        <span className={"value"}>{entityId}</span>
                        <span>{I18n.t("sfo.issuerId")}</span>
                        <span className={"value"}>{issuerId}</span>
                        <span>{I18n.t("sfo.userId")}</span>
                        <span className={"value"}>{userId}</span>
                        <span>{I18n.t("sfo.timestamp")}</span>
                        <span className={"value"}>{timestamp}</span>
                    </div>
                </div>
            </div>

        );
    }

    if (loading) {
        return <SpinnerField/>
    }

    const timestamp = capitalize(new Intl.DateTimeFormat(`${I18n.locale}-${I18n.locale.toUpperCase()}`,
        {dateStyle: "full", timeStyle: "long"}).format(new Date()));

    return (
        <div className="mod-service-denied">
            <div className="content-container">
                <div className="content">
                    <h1 dangerouslySetInnerHTML={{__html: DOMPurify.sanitize(I18n.t("sfo.title", {name: escapeHtml(serviceName)}))}}/>
                    <NoAccessIcon/>
                </div>
            </div>
            <div className="info-container">
                <div className="info">
                    {invitationsBlock()}
                    {gainingAccessBlock()}
                    {gettingSupportBlock()}
                </div>
            </div>
        </div>
    );
}
