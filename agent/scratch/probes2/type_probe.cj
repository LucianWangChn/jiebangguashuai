package probe

import std.collection.*

public open class Animal {
    public let name: String
    public init(name: String) {
        this.name = name
    }
}

public class Dog <: Animal {
    public init(name: String) {
        super(name)
    }
    public func bark(): String {
        return "woof"
    }
}

public class Cat <: Animal {
    public init(name: String) {
        super(name)
    }
    public func meow(): String {
        return "meow"
    }
}

public interface Tool {
    func name(): String
}

public class ToolA <: Tool {
    public init() {}
    public func name(): String {
        return "a"
    }
    public func doA(): String {
        return "A-work"
    }
}

public class Registry {
    public var tools: ArrayList<Tool> = ArrayList<Tool>()
    public var a: Option<ToolA> = None
    public init() {}
    public func register(t: Tool): Unit {
        tools.add(t)
        match (t) {
            case x: ToolA => a = Some(x)
            case _ => ()
        }
    }
}

main(): Int64 {
    let reg = Registry()
    reg.register(ToolA())
    var got = "none"
    match (reg.a) {
        case Some(x) => got = x.doA()
        case None => ()
    }
    println("registered-tool=" + got)
    println("tools=" + reg.tools.size.toString())

    let animals: ArrayList<Animal> = ArrayList<Animal>()
    animals.add(Dog("d1"))
    animals.add(Cat("c1"))
    var sounds = ""
    for (an in animals) {
        match (an) {
            case d: Dog => sounds += d.bark() + ";"
            case c: Cat => sounds += c.meow() + ";"
            case _ => ()
        }
    }
    println("sounds=" + sounds)
    return 0
}
