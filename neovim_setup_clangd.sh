#!/usr/bin/env bash

#for projects using cmake to get additional info from clangd:
# cmake -B build -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
# ln -sf build/compile_commands.json .

set -euo pipefail

echo "=== Installing C++ development tools ==="

sudo zypper install -y \
    neovim \
    git \
    clang-tools \
    gcc-c++ \
    cmake \
    ninja \
    gdb

# Check Neovim version
NVIM_VERSION=$(nvim --version | head -n 1 | grep -oE '[0-9]+\.[0-9]+')

if ! [[ "$NVIM_VERSION" =~ ^0\.([0-9]+)$ ]] || (( BASH_REMATCH[1] < 11 )); then
    echo "Error: Neovim 0.11 or newer is required."
    exit 1
fi

# Install nvim-lspconfig without a plugin manager
PLUGIN_DIR="$HOME/.local/share/nvim/site/pack/clangd/start/nvim-lspconfig"

mkdir -p "$(dirname "$PLUGIN_DIR")"

if [ -d "$PLUGIN_DIR/.git" ]; then
    echo "Updating nvim-lspconfig..."
    git -C "$PLUGIN_DIR" pull --ff-only
else
    echo "Installing nvim-lspconfig..."
    git clone https://github.com/neovim/nvim-lspconfig.git "$PLUGIN_DIR"
fi

# Create Neovim configuration
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/nvim"
mkdir -p "$CONFIG_DIR/after/plugin"

cat > "$CONFIG_DIR/after/plugin/clangd.lua" <<'EOF'
-- Enable clangd
vim.lsp.enable('clangd')

-- Show diagnostic messages inline
vim.diagnostic.config({
    virtual_text = {
        prefix = '●',
        spacing = 4,
    },

    signs = true,
    underline = true,
    update_in_insert = false,

    severity_sort = true,

    float = {
        border = 'rounded',
        source = true,
    },
})

-- C++ LSP keybindings
vim.api.nvim_create_autocmd('LspAttach', {
    callback = function(event)
        local opts = { buffer = event.buf }

        vim.keymap.set('n', '<leader>d', vim.diagnostic.open_float, opts)
        vim.keymap.set('n', '[d', vim.diagnostic.goto_prev, opts)
        vim.keymap.set('n', ']d', vim.diagnostic.goto_next, opts)
        vim.keymap.set('n', 'gd', vim.lsp.buf.definition, opts)
        vim.keymap.set('n', 'gr', vim.lsp.buf.references, opts)
        vim.keymap.set('n', 'K', vim.lsp.buf.hover, opts)
        vim.keymap.set('n', '<leader>rn', vim.lsp.buf.rename, opts)
        vim.keymap.set('n', '<leader>ca', vim.lsp.buf.code_action, opts)
    end,
})
EOF

echo ""
echo "=================================="
echo " clangd installation completed!"
echo "=================================="
echo ""
echo "clangd version:"
clangd --version

echo ""
echo "Restart Neovim and open a C++ file."
echo "Check LSP status with:"
echo "  :checkhealth vim.lsp"
echo ""
echo "Keybindings:"
echo "  gd         Go to definition"
echo "  gr         Find references"
echo "  K          Show documentation"
echo "  <leader>rn Rename symbol"
echo "  <leader>ca Code actions"
