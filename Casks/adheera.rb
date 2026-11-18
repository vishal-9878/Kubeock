cask "adheera" do
  arch arm: "arm64", intel: "x86_64"

  version "0.6.5"
  sha256 arm:   "0e005dad09ceba5453567c2259aa49354763334c67c73c76ef405fdf02dd5cf4",
         intel: "455ca17a4803515dc2d46724a9b4bfd59a3ed8d085330c8353c39b640ad2211f"

  url "https://github.com/vishal-9878/adheera/releases/download/v#{version}/adheera-#{version}-macos-#{arch}.pkg"
  name "Adheera"
  desc "Agentless desktop app for Docker, PM2 and Kubernetes on many servers, over SSH"
  homepage "https://github.com/vishal-9878/adheera"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "adheera-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: ["io.github.vishal-9878.adheera", "io.github.vishal-9878.dctl"],
            delete:  [
              "/Applications/adheera.app",
              "/usr/local/bin/adheera",
              "/usr/local/bin/adheera-ui",
              "/usr/local/lib/adheera",
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/adheera",
    "~/.config/adheera",
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
