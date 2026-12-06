// Step-card JavaScript scanner (Process Intel, roadmap §4.8, R58).
//
// Reads {sources: [{key, code}]} as JSON on stdin and writes {key: result} as JSON on stdout.
// The scanned code is only parsed with acorn (path given as argv[2]); it is never evaluated.
// Each result: {ok, error, buttons, dynamic, handlers, throws}.
'use strict'

const acorn = require(process.argv[2])
const ECMA = parseInt(acorn.version, 10) >= 8 ? 'latest' : 2020
const DYNAMIC = new Set(['toggle_reqd', 'toggle_display', 'toggle_enable', 'set_df_property', 'set_query'])
const CALLERS = new Set(['open_mapped_doc', 'map_current_doc', 'call', 'xcall'])
const MAX_DEPTH = 2

function parse(code) {
  const opts = {
    ecmaVersion: ECMA,
    locations: true,
    allowReturnOutsideFunction: true,
    allowAwaitOutsideFunction: true,
    allowHashBang: true,
  }
  try {
    return acorn.parse(code, { ...opts, sourceType: 'script' })
  } catch (first) {
    try {
      return acorn.parse(code, { ...opts, sourceType: 'module' })
    } catch (_second) {
      throw first
    }
  }
}

function isNode(value) {
  return value && typeof value === 'object' && typeof value.type === 'string'
}

function isFn(node) {
  return isNode(node) && /Function/.test(node.type)
}

function keyName(key) {
  if (!key) return null
  if (key.type === 'Identifier') return key.name
  if (key.type === 'Literal') return String(key.value)
  return null
}

// '"X"', __("X") and `X` (no expressions) -> "X"; anything else -> null
function text(node) {
  if (!node) return null
  if (node.type === 'Literal' && typeof node.value === 'string') return node.value
  if (node.type === 'CallExpression' && node.callee.type === 'Identifier' && node.callee.name === '__' && node.arguments.length)
    return text(node.arguments[0])
  if (node.type === 'TemplateLiteral' && node.expressions.length === 0) return node.quasis.map((q) => q.value.cooked).join('')
  return null
}

function memberName(callee) {
  if (!callee) return null
  if (callee.type === 'MemberExpression') return keyName(callee.property)
  if (callee.type === 'Identifier') return callee.name
  return null
}

// frappe.ui.form.on -> "frappe.ui.form.on"
function dotted(node) {
  if (!node) return null
  if (node.type === 'Identifier') return node.name
  if (node.type === 'ThisExpression') return 'this'
  if (node.type === 'MemberExpression' && !node.computed) {
    const left = dotted(node.object)
    return left ? `${left}.${node.property.name}` : null
  }
  return null
}

function walk(node, ctx, visit) {
  if (!isNode(node)) return
  visit(node, ctx)
  if (node.type === 'IfStatement') {
    walk(node.test, ctx, visit)
    walk(node.consequent, { ...ctx, cond: { node: node.test, negated: false } }, visit)
    if (node.alternate) walk(node.alternate, { ...ctx, cond: { node: node.test, negated: true } }, visit)
    return
  }
  let next = ctx
  if ((node.type === 'Property' || node.type === 'MethodDefinition' || node.type === 'PropertyDefinition') && isFn(node.value))
    next = { ...ctx, fn: keyName(node.key) || ctx.fn, cond: null }
  else if (node.type === 'FunctionDeclaration' && node.id) next = { ...ctx, fn: node.id.name, cond: null }
  else if (node.type === 'VariableDeclarator' && isFn(node.init) && node.id.type === 'Identifier')
    next = { ...ctx, fn: node.id.name, cond: null }
  else if (node.type === 'AssignmentExpression' && isFn(node.right))
    next = { ...ctx, fn: memberName(node.left) || ctx.fn, cond: null }
  for (const key of Object.keys(node)) {
    if (key === 'loc' || key === 'start' || key === 'end' || key === 'type') continue
    const child = node[key]
    if (Array.isArray(child)) child.forEach((c) => walk(c, next, visit))
    else if (isNode(child)) walk(child, next, visit)
  }
}

// every function in the file by the name it is reachable under (declaration, method, object key, assignment)
function namedFunctions(ast) {
  const out = {}
  const add = (name, fn) => {
    if (name && isFn(fn)) (out[name] ||= []).push(fn)
  }
  walk(ast, {}, (node) => {
    if (node.type === 'FunctionDeclaration' && node.id) add(node.id.name, node)
    else if (node.type === 'MethodDefinition' || node.type === 'Property' || node.type === 'PropertyDefinition') add(keyName(node.key), node.value)
    else if (node.type === 'VariableDeclarator' && node.id.type === 'Identifier') add(node.id.name, node.init)
    else if (node.type === 'AssignmentExpression') add(memberName(node.left), node.right)
  })
  return out
}

class Scanner {
  constructor(code) {
    this.code = code
    this.ast = parse(code)
    this.functions = namedFunctions(this.ast)
  }

  src(node) {
    return this.code.slice(node.start, node.end).replace(/\s+/g, ' ').slice(0, 200)
  }

  condition(ctx) {
    if (!ctx.cond) return null
    const t = this.src(ctx.cond.node)
    return ctx.cond.negated ? `not (${t})` : t
  }

  // what a button handler leads to: method literals and DocTypes, following same-file functions it calls
  targets(node, depth = 0, seen = new Set()) {
    const out = []
    if (!isNode(node)) return out
    const follow = (name) => {
      if (!name || depth >= MAX_DEPTH || seen.has(name)) return
      seen.add(name)
      for (const fn of this.functions[name] || []) out.push(...this.targets(fn, depth + 1, seen))
    }
    if (node.type === 'Identifier' || node.type === 'MemberExpression') {
      follow(memberName(node))
      return out
    }
    if (node.type === 'CallExpression' && memberName(node.callee) === 'bind' && node.callee.type === 'MemberExpression') {
      follow(memberName(node.callee.object))
      return out
    }
    walk(node, {}, (n) => {
      if (n.type !== 'CallExpression') return
      const name = memberName(n.callee)
      const full = dotted(n.callee) || ''
      if (CALLERS.has(name)) {
        const method = this.methodOf(n)
        if (method) out.push({ kind: name, method })
      } else if (full === 'frappe.new_doc' || full === 'frappe.model.open_new_doc') {
        const doctype = text(n.arguments[0])
        if (doctype) out.push({ kind: 'new_doc', doctype })
      } else if (full === 'frappe.set_route' && ['Form', 'List'].includes(text(n.arguments[0]))) {
        const doctype = text(n.arguments[1])
        if (doctype) out.push({ kind: 'set_route', doctype })
      } else if (name === 'trigger') {
        follow(text(n.arguments[0]))
      } else if (n.callee.type === 'MemberExpression') {
        follow(name)
      }
    })
    return out
  }

  methodOf(call) {
    const first = call.arguments[0]
    if (text(first)) return text(first)
    if (first && first.type === 'ObjectExpression') {
      const prop = first.properties.find((p) => p.type === 'Property' && keyName(p.key) === 'method')
      return prop ? text(prop.value) : null
    }
    return null
  }

  fields(node) {
    if (!node) return []
    if (node.type === 'ArrayExpression') return node.elements.map(text).filter(Boolean)
    const t = text(node)
    return t ? [t] : []
  }

  scan() {
    const out = { ok: true, buttons: [], dynamic: [], handlers: [], throws: [] }
    walk(this.ast, { fn: null, cond: null }, (node, ctx) => {
      if (node.type !== 'CallExpression') return
      const name = memberName(node.callee)
      const full = dotted(node.callee)
      const args = node.arguments
      const line = node.loc.start.line
      if (name === 'add_custom_button') {
        out.buttons.push({
          label: text(args[0]) || (args[0] ? this.src(args[0]) : ''),
          group: text(args[2]),
          line,
          handler: ctx.fn,
          condition: this.condition(ctx),
          targets: this.targets(args[1]),
        })
      } else if (DYNAMIC.has(name) && node.callee.type === 'MemberExpression') {
        const item = { action: name, fields: this.fields(args[0]), line, handler: ctx.fn }
        if (name === 'set_df_property') {
          item.property = text(args[1])
          item.value = args[2] ? this.src(args[2]) : null
          if (text(args[3] || null)) item.table = text(args[3])
        } else if (name === 'set_query' && text(args[1])) {
          item.table = text(args[1])
        } else if (name !== 'set_query' && args[1]) {
          item.value = this.src(args[1])
        }
        if (item.fields.length) out.dynamic.push(item)
      } else if (full === 'frappe.ui.form.on' && text(args[0])) {
        const events = args[1] && args[1].type === 'ObjectExpression'
          ? args[1].properties.map((p) => keyName(p.key)).filter(Boolean)
          : [text(args[1])].filter(Boolean)
        out.handlers.push({ doctype: text(args[0]), events, line })
      } else if (full === 'frappe.throw') {
        out.throws.push({ message: text(args[0]) || (args[0] ? this.src(args[0]) : ''), condition: this.condition(ctx), line, handler: ctx.fn })
      }
    })
    return out
  }
}

function main() {
  let input = ''
  process.stdin.setEncoding('utf8')
  process.stdin.on('data', (chunk) => (input += chunk))
  process.stdin.on('end', () => {
    const result = {}
    for (const { key, code } of JSON.parse(input).sources || []) {
      try {
        result[key] = new Scanner(code || '').scan()
      } catch (e) {
        result[key] = { ok: false, error: String(e && e.message ? e.message : e) }
      }
    }
    process.stdout.write(JSON.stringify(result))
  })
}

main()
