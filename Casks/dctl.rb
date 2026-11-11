cask "dctl" do
  arch arm: "arm64", intel: "x86_64"

  version "0.4.22"
  sha256 arm:   "05cc242021e09729155e56f520a6f7e5032daee772276c3d97acefe93327c876",
         intel: "f8b95fd482f9f04be9340e6ea8df227aa58be45569b2b018406b196f69cf9cfc"

  url "https://github.com/vishal-9878/dctl/releases/download/v#{version}/dctl-#{version}-macos-#{arch}.pkg"
  name "dctl"
  desc "Agentless desktop app for Docker and PM2 on many servers, over SSH"
  homepage "https://github.com/vishal-9878/dctl"

  livecheck do
    url :url
    strategy :github_latest
  end

  pkg "dctl-#{version}-macos-#{arch}.pkg"

  uninstall pkgutil: "io.github.vishal-9878.dctl",
            delete:  [
              "/Applications/dctl.app",
              "/usr/local/bin/dctl",
              "/usr/local/bin/dctl-ui",
              "/usr/local/lib/dctl",
            ]

  zap trash: [
    "~/.cache/dctl",
    "~/.config/dctl",
  ]
end
