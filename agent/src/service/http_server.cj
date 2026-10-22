// http_server.cj —— stdx Product Agent HTTP Server 与 --serve 配置入口。

package agent.service

import agent.adapter.*
import agent.internal.*
import std.convert.*
import std.env.*
import stdx.net.http.*

public class ProductAgentHttpServer {
    private let host: String
    private let port: UInt16
    private let apiToken: String
    private let application: ProductAgentApplication
    private let services: Option<DurableServiceApplication>
    private let clients: Array<ServiceClientIdentity>

    public init(host: String, port: UInt16, apiToken: String, application: ProductAgentApplication,
        services!: Option<DurableServiceApplication> = None, clients!: Array<ServiceClientIdentity> = []) {
        this.host = host
        this.port = port
        this.apiToken = apiToken
        this.application = application
        this.services = services
        this.clients = clients
    }

    public func serve(): Unit {
        let server = ServerBuilder().addr(host).port(port).build()

        let healthHandler: HttpRequestHandler = FuncHandler({ context =>
            if (context.request.method != "GET") {
                write(context, ServiceJson.error(405, "METHOD_NOT_ALLOWED", "GET required"))
                return
            }
            let body = JsonUtil.stringify(JObject([
                ("ok", JBool(true)),
                ("service", JString("product-agent")),
                ("contract_version", JString("0.1-draft1")),
                ("task_count", JInt(application.taskCount()))
            ]))
            write(context, ServiceResponse(200, body))
        })

        let requestHandler: HttpRequestHandler = FuncHandler({ context =>
            if (context.request.method != "POST") {
                write(context, ServiceJson.error(405, "METHOD_NOT_ALLOWED", "POST required"))
                return
            }
            if (!authorized(context)) {
                write(context, ServiceJson.error(401, "UNAUTHORIZED", "invalid Agent API token"))
                return
            }
            match (readBody(context)) {
                case Some(body) => write(context, application.submitJson(body))
                case None => ()
            }
        })

        let authorizationHandler: HttpRequestHandler = FuncHandler({ context =>
            if (context.request.method != "POST") {
                write(context, ServiceJson.error(405, "METHOD_NOT_ALLOWED", "POST required"))
                return
            }
            if (!authorized(context)) {
                write(context, ServiceJson.error(401, "UNAUTHORIZED", "invalid Agent API token"))
                return
            }
            match (readBody(context)) {
                case Some(body) => write(context, application.authorizeJson(body))
                case None => ()
            }
        })

        let taskHandler: HttpRequestHandler = FuncHandler({ context =>
            if (context.request.method != "GET") {
                write(context, ServiceJson.error(405, "METHOD_NOT_ALLOWED", "GET required"))
                return
            }
            if (!authorized(context)) {
                write(context, ServiceJson.error(401, "UNAUTHORIZED", "invalid Agent API token"))
                return
            }
            match (queryValue(context, "request_id")) {
                case Some(value) => write(context, application.task(value))
                case None => write(context,
                    ServiceJson.error(400, "INVALID_REQUEST", "request_id query is required"))
            }
        })

        let snapshotHandler: HttpRequestHandler = FuncHandler({ context =>
            if (context.request.method != "GET") {
                write(context, ServiceJson.error(405, "METHOD_NOT_ALLOWED", "GET required"))
                return
            }
            if (!authorized(context)) {
                write(context, ServiceJson.error(401, "UNAUTHORIZED", "invalid Agent API token"))
                return
            }
            match (queryValue(context, "device_id")) {
                case Some(value) => write(context, application.snapshot(value))
                case None => write(context,
                    ServiceJson.error(400, "INVALID_REQUEST", "device_id query is required"))
            }
        })

        let servicesHandler: HttpRequestHandler = FuncHandler({ context =>
            match (servicePrincipal(context)) {
                case None => write(context, ServiceJson.error(401,"UNAUTHORIZED","invalid service client"))
                case Some(identity) =>
                    let principal = identity.principal
                    match (services) {
                        case None => write(context, ServiceJson.error(503,"SERVICE_DISABLED","durable services disabled"))
                        case Some(app) =>
                            if (context.request.method == "POST") {
                                match (readBody(context)) { case Some(body) => write(context, app.create(body,principal))
                                    case None => () }
                            } else if (context.request.method == "GET") {
                                match ((queryValue(context,"service_id"),queryValue(context,"principal"))) {
                                    case (Some(id),Some(owner)) =>
                                        if (owner != principal) {
                                            write(context,ServiceJson.error(403,"PRINCIPAL_MISMATCH","client principal mismatch"))
                                        } else { write(context,app.get(id,principal)) }
                                    case _ => write(context,ServiceJson.error(400,"INVALID_SERVICE","service_id and principal required"))
                                }
                            } else { write(context,ServiceJson.error(405,"METHOD_NOT_ALLOWED","GET or POST required")) }
                    }
            }
        })
        let actionHandler: HttpRequestHandler = FuncHandler({ context =>
            if (context.request.method != "POST") {
                write(context,ServiceJson.error(405,"METHOD_NOT_ALLOWED","POST required"))
                return
            }
            match (servicePrincipal(context)) {
                case None => write(context,ServiceJson.error(401,"UNAUTHORIZED","invalid service client"))
                case Some(identity) => match (services) {
                    case None => write(context,ServiceJson.error(503,"SERVICE_DISABLED","durable services disabled"))
                    case Some(app) => match (readBody(context)) {
                        case Some(body) => write(context,app.action(body,identity.principal,clientId: identity.client_id))
                        case None => ()
                    }
                }
            }
        })
        server.distributor.register("/api/v1/services",servicesHandler)
        server.distributor.register("/api/v1/service-actions",actionHandler)
        server.distributor.register("/health", healthHandler)
        server.distributor.register("/api/v1/requests", requestHandler)
        server.distributor.register("/api/v1/authorizations", authorizationHandler)
        server.distributor.register("/api/v1/tasks", taskHandler)
        server.distributor.register("/api/v1/snapshot", snapshotHandler)
        println("PRODUCT_AGENT_READY host=${host} port=${port}")
        server.serve()
    }

    private func authorized(context: HttpContext): Bool {
        let expected = "Bearer ${apiToken}"
        for (value in context.request.headers.get("Authorization")) {
            if (value == expected) {
                return true
            }
        }
        for (value in context.request.headers.get("authorization")) {
            if (value == expected) {
                return true
            }
        }
        return false
    }

    private func servicePrincipal(context: HttpContext): Option<ServiceClientIdentity> {
        var values = context.request.headers.get("Authorization")
        if (values.size == 0) { values = context.request.headers.get("authorization") }
        if (values.size != 1) { return None }
        var credential = ""
        for (value in values) { credential = value }
        for (client in clients) {
            if (credential == "Bearer ${client.token}") { return Some(client) }
        }
        return None
    }

    private func readBody(context: HttpContext): Option<String> {
        let length = try {
            context.request.bodySize.getOrThrow()
        } catch (_: Exception) {
            write(context, ServiceJson.error(400, "INVALID_REQUEST", "Content-Length is required"))
            return None
        }
        if (length <= 0 || length > 16384) {
            write(context, ServiceJson.error(413, "INVALID_BODY_SIZE", "body must be 1..16384 bytes"))
            return None
        }
        try {
            let bytes = Array<UInt8>(length, repeat: 0)
            var offset: Int64 = 0
            while (offset < length) {
                let remaining = length - offset
                let chunk = Array<UInt8>(remaining, repeat: 0)
                let read = context.request.body.read(chunk)
                if (read <= 0) {
                    write(context, ServiceJson.error(400, "INVALID_REQUEST", "request body ended early"))
                    return None
                }
                for (index in 0..read) {
                    bytes[offset + index] = chunk[index]
                }
                offset += read
            }
            return Some(String.fromUtf8(bytes))
        } catch (e: Exception) {
            write(context, ServiceJson.error(400, "INVALID_REQUEST", "request body is not valid UTF-8"))
            return None
        }
    }

    private static func queryValue(context: HttpContext, name: String): Option<String> {
        match (context.request.url.queryForm.get(name)) {
            case Some(value) =>
                let text = value.toString().trimAscii()
                if (text.isEmpty()) {
                    return None
                }
                return Some(text)
            case None => return None
        }
    }

    private static func write(context: HttpContext, response: ServiceResponse): Unit {
        context.responseBuilder.status(response.status)
        context.responseBuilder.header("Content-Type", "application/json; charset=utf-8")
        context.responseBuilder.header("Cache-Control", "no-store")
        context.responseBuilder.body(response.body)
    }
}

public class ProductAgentServiceCli {
    private static let DEFAULT_HOST: String = "127.0.0.1"
    private static let DEFAULT_PORT: String = "8790"
    private static let DEFAULT_GATEWAY_URL: String = "http://127.0.0.1:8787"

    public static func run(args: Array<String>): Int64 {
        if (args.size < 1 || args.size > 3 || args[0] != "--serve") {
            return usage()
        }
        let apiToken = envOr("JBG_AGENT_API_TOKEN", "")
        let gatewayToken = envOr("GATEWAY_API_TOKEN", "")
        if (apiToken.isEmpty()) {
            throw ContractError("JBG_AGENT_API_TOKEN is required in --serve mode")
        }
        if (gatewayToken.isEmpty()) {
            throw ContractError("GATEWAY_API_TOKEN is required in --serve mode")
        }
        if (apiToken == gatewayToken) {
            throw ContractError("JBG_AGENT_API_TOKEN and GATEWAY_API_TOKEN must be different")
        }
        let host = if (args.size >= 2) { args[1] } else { envOr("JBG_AGENT_BIND_HOST", DEFAULT_HOST) }
        validateHost(host)
        let portText = if (args.size >= 3) { args[2] } else { envOr("JBG_AGENT_PORT", DEFAULT_PORT) }
        let port = parsePort(portText)
        let adapter = RealGatewayAdapter(
            baseUrl: envOr("JBG_GATEWAY_BASE_URL", DEFAULT_GATEWAY_URL),
            bearerToken: gatewayToken
        )
        let application = ProductAgentApplication(adapter)
        let clients = ServiceClientIdentity.parse(envOr("JBG_AGENT_CLIENTS_JSON","[]"))
        for (client in clients) {
            if (client.token == apiToken || client.token == gatewayToken) {
                throw ContractError("service client token must differ from legacy and Gateway tokens")
            }
        }
        let transport = StdHttpGatewayTransport(envOr("JBG_GATEWAY_BASE_URL",DEFAULT_GATEWAY_URL),
            bearerToken: gatewayToken)
        let services = DurableServiceApplication(DurableServiceRepository(transport),application)
        ProductAgentHttpServer(host, port, apiToken, application,services: Some(services),clients: clients).serve()
        return 0
    }

    private static func validateHost(host: String): Unit {
        if (host.trimAscii().isEmpty() || host.contains("://") || host.contains("/") ||
            host.contains(" ") || host.contains("\t") || host.contains("\r") || host.contains("\n")) {
            throw ContractError("JBG_AGENT_BIND_HOST must be a host or IP address without a URL scheme")
        }
    }

    private static func parsePort(value: String): UInt16 {
        let parsed = try {
            Int64.parse(value)
        } catch (_: Exception) {
            throw ContractError("JBG_AGENT_PORT must be numeric")
        }
        if (parsed < 1 || parsed > 65535) {
            throw ContractError("JBG_AGENT_PORT must be in 1..65535")
        }
        return UInt16(parsed)
    }

    private static func envOr(name: String, fallback: String): String {
        match (getVariable(name)) {
            case Some(value) =>
                let normalized = value.trimAscii()
                if (!normalized.isEmpty()) {
                    return normalized
                }
                return fallback
            case None => return fallback
        }
    }

    private static func usage(): Int64 {
        println("usage: agent.exe --serve [bind_host] [port]")
        println("env: JBG_AGENT_API_TOKEN, JBG_AGENT_BIND_HOST, JBG_AGENT_PORT, " +
            "JBG_GATEWAY_BASE_URL, GATEWAY_API_TOKEN")
        return 2
    }
}
