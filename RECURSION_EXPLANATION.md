# How Python Detects Infinite Recursion

## The Problem

In your code, you had this circular call pattern:

```python
# In mcp_client.py
async def get_current_gw_meta(self):
    return await self.call_tool("get_current_gw_meta")  # Calls call_tool()

async def call_tool(self, tool_name, **kwargs):
    if tool_name == "get_current_gw_meta":
        return await self.get_current_gw_meta(**kwargs)  # Calls get_current_gw_meta() again!
```

This creates an infinite loop:
1. `get_current_gw_meta()` → calls `call_tool()`
2. `call_tool()` → calls `get_current_gw_meta()` again
3. `get_current_gw_meta()` → calls `call_tool()` again
4. ... and so on forever!

## How Python Detects It

Python doesn't actually "detect" infinite recursion in the sense of analyzing your code structure. Instead, it has a **built-in recursion limit** that prevents stack overflow crashes.

### The Recursion Limit

Python maintains a **call stack** that tracks function calls. Each time a function calls another function (or itself), a new frame is added to the stack. When the function returns, the frame is removed.

**By default, Python's recursion limit is 1000 calls deep.** This means:
- You can have up to 1000 nested function calls
- If you exceed this, Python raises a `RecursionError`

### Why This Limit Exists

1. **Prevents Stack Overflow**: Without a limit, infinite recursion would eventually crash your program (or even your system) by consuming all available memory
2. **Catches Bugs Early**: It's better to get a clear `RecursionError` than a mysterious crash
3. **Performance**: Deep recursion can be slow; the limit encourages iterative solutions

### How It Works

```python
import sys

# Check the current recursion limit
print(sys.getrecursionlimit())  # Usually 1000

# You can change it (but be careful!)
sys.setrecursionlimit(2000)  # Increase to 2000
```

When Python detects you've exceeded the limit, it raises:
```
RecursionError: maximum recursion depth exceeded
```

### In Your Case

Your infinite recursion hit the limit after ~1000 calls:
- Call 1: `get_current_gw_meta()` → `call_tool()`
- Call 2: `call_tool()` → `get_current_gw_meta()`
- Call 3: `get_current_gw_meta()` → `call_tool()`
- ...
- Call 1000: Python says "STOP!" and raises `RecursionError`

## The Fix

Instead of calling `call_tool()` which creates the loop, we now call the underlying function directly:

```python
async def get_current_gw_meta(self):
    # Import the actual function from main.py
    from fpl_mcp_server.main import get_current_gw_meta
    
    # Unwrap the FastMCP decorator to get the real function
    if hasattr(get_current_gw_meta, 'func'):
        func = get_current_gw_meta.func
    else:
        func = get_current_gw_meta
    
    # Call it directly - no recursion!
    return await func()
```

This breaks the circular dependency:
- `get_current_gw_meta()` → calls the actual function from `main.py`
- No more loop!

## Key Takeaways

1. **Python's recursion limit is built-in** - it's part of the Python interpreter itself, not a package
2. **Default limit is 1000** - you can check/change it with `sys.getrecursionlimit()` and `sys.setrecursionlimit()`
3. **It prevents crashes** - better to get a `RecursionError` than a system crash
4. **It catches bugs** - infinite recursion is usually a programming error, not intentional
5. **The fix**: Break the circular call pattern by calling functions directly instead of through dispatchers

## Testing the Limit

You can test this yourself:

```python
def infinite_recursion(n=0):
    print(f"Call {n}")
    return infinite_recursion(n + 1)

infinite_recursion()  # Will raise RecursionError after ~1000 calls
```

This will print numbers 0-996 (or so) and then raise `RecursionError: maximum recursion depth exceeded`.
