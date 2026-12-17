"""Resolve native equivalents of Kotlin object/class and Object::method entrypoints."""


def entrypoint(bindings,reference):
    name,sep,member=reference.partition('::')
    value=bindings[name]
    if isinstance(value,type): value=value()
    if sep:
        if not member.isidentifier() or member.startswith('_'): raise ValueError('Invalid entrypoint member')
        value=getattr(value,member)
    return value


def pre_init(api): api.provide_service(entrypoint)
